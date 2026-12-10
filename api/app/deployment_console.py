"""Mirror a local deployment command to a bounded, redacted console spool."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

TOOLS = {"terraform": "terraform", "ansible": "ansible-playbook", "aws": "aws"}
TAIL_SIZE = 200
MAX_EVENTS = 10_000
MAX_CURSOR = 2**63 - 1
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
ANSIBLE_HEADING = re.compile(r"(PLAY|TASK) \[(.{1,140})\] \*+")
ANSIBLE_LITERAL_NAME = re.compile(r"^[ \t]*-[ \t]+name:[ \t]+([\w][\w .()/+-]{0,139})[ \t]*$", re.MULTILINE)
TF_COUNTS = re.compile(r"(?:Plan: \d+ to add, \d+ to change, \d+ to destroy|"
                       r"Apply complete! Resources: \d+ added, \d+ changed, \d+ destroyed)\.")
TF_RESOURCE = re.compile(
    r"((?:module\.[\w-]+(?:\[(?:\d+|\*)\])?\.)*(?:data\.)?[\w-]+\.[\w-]+(?:\[(?:\d+|\*)\])?): "
    r"((?:Creating|Modifying|Destroying|Reading|Still (?:creating|modifying|destroying|reading))"
    r"\.\.\.(?: \[\d+[hms](?:\d+[hms])* elapsed\])?|"
    r"(?:Creation|Modifications|Destruction|Read) complete after \d+[hms](?:\d+[hms])*)(?: \[id=.*\])?"
)
ANSIBLE_RESULT = re.compile(r"(ok|changed|skipping|fatal|failed): \[([\w.-]{1,96})\](?:.*)")
ANSIBLE_TOTALS = re.compile(r"([\w.-]{1,96})\s+: ((?:(?:ok|changed|unreachable|failed|skipped|rescued|ignored)=\d+\s*)+)")
SENSITIVE_FIELD = re.compile(
    r"""(?i)\b[\w.-]*(?:password|passwd|secret|token|private[_-]?key|access[_-]?key|authorization|credential)"""
    r"""[\w.-]*["']?\s*[:=]\s*|--(?:password|token|private-key|secret-key)(?:\s+|=)"""
)
CREDENTIAL_IN_URL = re.compile(r"(?<=://)[^/\s@]+@")
AWS_ACCESS_KEY = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
BEARER = re.compile(r"(?i)\b(?:bearer|basic)\s+[a-zA-Z0-9._~+/=-]{8,}")
PRIVATE_KEY_START = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
PRIVATE_KEY_END = re.compile(r"-----END [A-Z0-9 ]*PRIVATE KEY-----")
TF_SOURCE_EXCERPT = re.compile(r"^\s*(?:│\s*)?\d+:\s")


def spool_path(directory: Path, stack_id: str) -> Path:
    return directory / (hashlib.sha256(stack_id.encode()).hexdigest() + ".sqlite3")


def console_directory() -> Path | None:
    if location := os.getenv("MGMT_DEPLOY_CONSOLE_DIR"):
        return Path(location).resolve()
    if runtime := os.getenv("MGMT_TERRAFORM_RUN_DIR"):
        return Path(runtime).resolve() / "deployment-console"
    if progress := os.getenv("MGMT_ANSIBLE_PROGRESS_DIR"):
        return Path(progress).resolve().with_name("deployment-console")
    return None


def ansible_task_names(directory: Path) -> frozenset[str]:
    files = [file for pattern in ("deploy*.yml", "prepare-hosts.yml", "backup-db.yml", "recover-db.yml", "restore-db.yml", "tasks/*.yml")
             for file in directory.glob(pattern)]
    if not files:
        raise FileNotFoundError(directory)
    return frozenset({"Gathering Facts"}.union(*(ANSIBLE_LITERAL_NAME.findall(file.read_text(encoding="utf-8"))
                                                for file in files)))


def public_line(tool: str, line: str, task_names: frozenset[str] = frozenset()) -> str | None:
    """Retain stable terminal progress fragments, excluding arbitrary payloads."""
    line = ANSI.sub("", line).strip()
    if len(line) > 512:
        return None
    if tool == "terraform":
        if TF_COUNTS.fullmatch(line):
            return line
        # Terraform addresses may include string keys. Keep the address without the key value.
        line = re.sub(r'\["(?:[^"\\]|\\.)*"\]', "[*]", line, count=8)
        if match := TF_RESOURCE.fullmatch(line):
            return f"{match[1]}: {match[2]}"
        if line in {"Initializing the backend...", "Initializing provider plugins..."}:
            return line
        if line.lstrip("│ ").startswith("Error:"):
            return "Error: see the original Terraform console for details."
    if tool == "ansible":
        if heading := ANSIBLE_HEADING.fullmatch(line):
            name = heading[2] if heading[2] in task_names else "started"
            return f"{heading[1]} [{name}] " + "*" * max(5, 78 - len(name) - len(heading[1]))
        if line.startswith("PLAY RECAP ") and line.endswith("*"):
            return "PLAY RECAP ****************************************************************"
        if match := ANSIBLE_RESULT.fullmatch(line):
            return f"{match[1]}: [{match[2]}]"
        if match := ANSIBLE_TOTALS.fullmatch(line):
            return f"{match[1]} : {match[2]}"
    if tool == "aws" and line.startswith(("An error occurred (", "aws: error:")):
        return "aws: error: see the original AWS CLI console for details."
    return None


class ConsoleSpool:
    def __init__(self, path: Path):
        self.path = path

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS console_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, payload TEXT NOT NULL
                )
            """)

    def append(self, kind: str, **payload):
        payload["at"] = datetime.now(UTC).isoformat()
        with closing(sqlite3.connect(self.path)) as connection, connection:
            event = connection.execute("INSERT INTO console_events (kind, payload) VALUES (?, ?)",
                                       (kind, json.dumps(payload, ensure_ascii=False)))
            connection.execute("DELETE FROM console_events WHERE id <= ?", (event.lastrowid - MAX_EVENTS,))

    def read(self, after: int | None) -> tuple[bool, list[tuple[int, str, str]]]:
        if not self.path.is_file():
            return False, []
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=1)) as connection:
            connection.execute("BEGIN")
            first, last = connection.execute("SELECT min(id), max(id) FROM console_events").fetchone()
            reset = after is not None and first is not None and (after < first - 1 or after > last)
            if after is None or reset:
                rows = connection.execute("SELECT * FROM console_events ORDER BY id DESC LIMIT ?", (TAIL_SIZE,)).fetchall()
                return reset, list(reversed(rows))
            rows = connection.execute("SELECT * FROM console_events WHERE id > ? ORDER BY id LIMIT ?",
                                      (after, TAIL_SIZE)).fetchall()
            return False, rows


def relay_command(command, publish, *, output=None, timeout=None, wait=None, **options) -> int:
    """Drain both pipes concurrently so progress reaches the spool while the child runs."""
    def copy_stream(source, name):
        continued = False
        with source:
            for raw in iter(lambda: source.readline(8192), b""):
                if output is not None:
                    output[name].write(raw)
                    output[name].flush()
                complete = raw.endswith(b"\n") or len(raw) < 8192
                if publish is not None and complete and not continued:
                    publish(name, raw.decode(errors="replace"))
                continued = not complete

    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options) as process:
        with ThreadPoolExecutor(max_workers=2) as workers:
            stdout = workers.submit(copy_stream, process.stdout, "stdout")
            stderr = workers.submit(copy_stream, process.stderr, "stderr")
            try:
                code = process.wait(timeout=timeout) if wait is None else wait(process)
            except BaseException:
                if process.poll() is None:
                    process.kill()
                process.wait()
                raise
            stdout.result()
            stderr.result()
    return 128 - code if code < 0 else code


class DashboardConsole:
    def __init__(self, spool: ConsoleSpool, run_id: str, tool: str = "terraform"):
        self.spool = spool
        self.run_id = run_id
        self.tool = tool
        self.unavailable = False
        self.private_key_streams = set()

    def append(self, kind: str, **payload):
        if self.unavailable:
            return
        try:
            self.spool.append(kind, run_id=self.run_id, tool=self.tool, **payload)
        except (OSError, sqlite3.Error):
            self.unavailable = True
            print("Could not write the dashboard console spool.", file=sys.stderr)

    def terminal_line(self, stream: str, line: str) -> str | None:
        text = ANSI.sub("", line).rstrip("\r\n")
        if stream in self.private_key_streams:
            if PRIVATE_KEY_END.search(text):
                self.private_key_streams.discard(stream)
            return None
        if PRIVATE_KEY_START.search(text):
            if not PRIVATE_KEY_END.search(text):
                self.private_key_streams.add(stream)
            return "[민감값 가림]"
        if self.tool == "terraform" and TF_SOURCE_EXCERPT.match(text):
            # A diagnostic can quote local tfvars verbatim. Keep its filename and message.
            return None
        if secret := SENSITIVE_FIELD.search(text):
            text = text[:secret.end()] + "[민감값 가림]"
        text = CREDENTIAL_IN_URL.sub("[민감값 가림]@", text)
        text = AWS_ACCESS_KEY.sub("[민감값 가림]", text)
        return BEARER.sub("[민감값 가림]", text)

    def publish(self, stream: str, line: str):
        if self.tool == "terraform" and stream == "stdout":
            text = public_line(self.tool, line)
        else:
            text = self.terminal_line(stream, line)
        if text:
            self.append("log", stream=stream, text=text)


def dashboard_console(stack_id: str, run_id: str) -> DashboardConsole | None:
    if (directory := console_directory()) is None:
        return None
    try:
        spool = ConsoleSpool(spool_path(directory, stack_id))
        spool.initialize()
    except (OSError, sqlite3.Error):
        print("Could not initialize the dashboard console spool.", file=sys.stderr)
        return None
    return DashboardConsole(spool, run_id)


def record(spool: ConsoleSpool, run_id: str, tool: str, args: list[str],
           task_names: frozenset[str] = frozenset()) -> int:
    spool.initialize()
    context = {"run_id": run_id, "tool": tool}
    spool.append("run", **context, status="running", exit_code=None)
    env = os.environ.copy()
    if tool == "ansible":
        env["PYTHONUNBUFFERED"] = "1"
    warned = False

    def publish(name, line):
        nonlocal warned
        if text := public_line(tool, line, task_names):
            try:
                spool.append("log", **context, stream=name, text=text)
            except (OSError, sqlite3.Error):
                if not warned:
                    print("Console spool is unavailable; command output continues locally.", file=sys.stderr)
                    warned = True

    try:
        code = relay_command([TOOLS[tool], *args], publish, env=env,
                             output={"stdout": sys.stdout.buffer, "stderr": sys.stderr.buffer})
    except OSError:
        spool.append("run", **context, status="failed", exit_code=127)
        raise
    try:
        spool.append("run", **context, status="succeeded" if code == 0 else "failed", exit_code=code)
    except sqlite3.Error:
        print("Could not record the command exit status in the console spool.", file=sys.stderr)
    return code


def main():
    from uuid import uuid4

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=os.getenv("MGMT_DEPLOY_CONSOLE_DIR"))
    parser.add_argument("--stack-id", required=True)
    parser.add_argument("--tool", choices=TOOLS, required=True)
    parser.add_argument("--ansible-playbooks-dir", type=Path, help="Approved checkout for displaying literal task names")
    parser.add_argument("args", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    args = options.args[1:] if options.args[:1] == ["--"] else options.args
    if options.directory is None or not args:
        parser.error("Specify --directory and the existing command arguments after --.")
    try:
        names = ansible_task_names(options.ansible_playbooks_dir) if options.ansible_playbooks_dir else frozenset()
        spool = ConsoleSpool(spool_path(options.directory.resolve(), options.stack_id))
        return record(spool, str(uuid4()), options.tool, args, names)
    except (OSError, sqlite3.Error) as exc:
        parser.exit(1, f"Could not start the local console recorder ({type(exc).__name__}).\n")


if __name__ == "__main__":
    sys.exit(main())
