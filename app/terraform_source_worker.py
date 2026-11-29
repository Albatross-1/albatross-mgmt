"""Linux host worker for isolated Terraform source previews."""

import argparse
import json
import os
import re
import resource
import signal
import socket
import stat
import subprocess
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory, TemporaryFile

import hcl2
from lark.exceptions import LarkError

from .terraform_source_protocol import (
    MAX_MESSAGE_BYTES, MAX_OUTPUT_BYTES, MAX_RESPONSE_BYTES, PREVIEW_OVERRIDE, validate_source_files,
)


TRUSTED_PROVIDERS = {"aws", "archive"}
ROOT_BLOCKS = {"terraform", "provider", "resource", "data", "variable", "locals", "output", "moved", "check"}
DISALLOWED_KEYS = {"provisioner", "connection", "action_trigger"}
FIXTURE_SUFFIXES = {".py", ".crt", ".pem", ".key", ".pub"}
AWS_OVERRIDE = {
    "allowed_account_ids": None,
    "skip_credentials_validation": True,
    "skip_requesting_account_id": True,
    "skip_metadata_api_check": True,
    "skip_region_validation": True,
}
CLI_CONFIG = '''provider_installation {
  filesystem_mirror {
    path = "/providers"
    include = ["registry.terraform.io/hashicorp/aws", "registry.terraform.io/hashicorp/archive"]
  }
}
'''
PLAN_COMMAND = ("plan", "-input=false", "-no-color", "-refresh=false", "-detailed-exitcode", "-lock=false")
HEADER = re.compile(r"^(Error|Warning): (.+)$", re.MULTILINE)
LOCATION = re.compile(r"^\s*on (.+?) line (\d+)(?:,|:|$)", re.MULTILINE)
STACK_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


def result(status="failed", *, stdout="", stderr="", diagnostics=None, error=None):
    return {"status": status, "stdout": stdout, "stderr": stderr, "diagnostics": diagnostics or [], "error": error}


def diagnostic(severity, summary, detail="", file=None, line=None, column=None):
    return {"severity": severity, "summary": summary[:4096], "detail": detail[:8192],
            "file": file[:256] if file else None, "line": line, "column": column}


def block_items(value):
    for block in value if isinstance(value, list) else [value]:
        if not isinstance(block, dict):
            raise ValueError("Expected Terraform blocks")
        yield from block.items()


def validate_resource_body(body):
    if isinstance(body, dict):
        for key, value in body.items():
            if key in DISALLOWED_KEYS:
                raise ValueError(f"The {key} block is disabled in source previews")
            validate_resource_body(value)
    elif isinstance(body, list):
        for item in body:
            validate_resource_body(item)


def unique_object(items):
    values = dict(items)
    if len(values) != len(items):
        raise ValueError("Duplicate Terraform JSON key")
    return values


def uses_aws(configuration):
    aws = False
    for block, value in block_items(configuration):
        if block not in ROOT_BLOCKS:
            raise ValueError(f"The {block} block is disabled in source previews")
        if block == "terraform":
            for key, setting in block_items(value):
                if key not in {"required_version", "required_providers"}:
                    raise ValueError(f"The terraform.{key} setting is disabled in source previews")
                if key == "required_providers":
                    for provider, requirement in block_items(setting):
                        if provider not in TRUSTED_PROVIDERS or not isinstance(requirement, dict):
                            raise ValueError("Only the mirrored HashiCorp AWS and Archive providers are enabled")
                        if requirement.get("source") not in (f"hashicorp/{provider}", f"registry.terraform.io/hashicorp/{provider}"):
                            raise ValueError("Only the mirrored HashiCorp AWS and Archive providers are enabled")
                        aws |= provider == "aws"
        if block == "provider":
            for provider, settings in block_items(value):
                if provider not in TRUSTED_PROVIDERS:
                    raise ValueError("Only the mirrored HashiCorp AWS and Archive providers are enabled")
                if any(key == "alias" for key, _ in block_items(settings)):
                    raise ValueError("Provider aliases are disabled in source previews")
                aws |= provider == "aws"
        if block in {"resource", "data", "check"}:
            validate_resource_body(value)
        if block in {"resource", "data"}:
            for kind, _ in block_items(value):
                if not (kind.startswith("aws_") or kind == "archive_file" or (block == "resource" and kind == "terraform_data")):
                    raise ValueError(f"The {kind} resource or data source is disabled in source previews")
                aws |= kind.startswith("aws_")
    return aws


def source_policy(files):
    aws = False
    invalid_syntax = False
    for item in files:
        name, content = item["path"], item["content"]
        try:
            parsed = json.loads(content, object_pairs_hook=unique_object) if name.endswith(".json") else hcl2.loads(content)
        except (ValueError, LarkError, RecursionError):
            invalid_syntax = True
            continue
        try:
            aws |= uses_aws(parsed)
        except (ValueError, RecursionError) as exc:
            return aws, invalid_syntax, diagnostic("error", "Source preview policy", str(exc), name)
    return aws, invalid_syntax, None


def read_fixtures(path):
    if path is None:
        return {}, {}
    with path.open("rb") as stream:
        raw = stream.read(MAX_MESSAGE_BYTES + 1)
    if len(raw) > MAX_MESSAGE_BYTES:
        raise ValueError("The preview fixture is too large")
    fixture = json.loads(raw)
    if not isinstance(fixture, dict) or set(fixture) - {"variables", "files"}:
        raise ValueError("Invalid preview fixture")
    variables, files = fixture.get("variables", {}), fixture.get("files", {})
    if not isinstance(variables, dict) or not isinstance(files, dict):
        raise ValueError("Invalid preview fixture variables or files")
    for name, content in files.items():
        path = PurePosixPath(name)
        if (not re.fullmatch(r"[A-Za-z0-9_./-]{1,200}", name) or path.is_absolute()
                or path.as_posix() != name or any(part.startswith(".") for part in path.parts)
                or path.suffix not in FIXTURE_SUFFIXES or not isinstance(content, str)):
            raise ValueError("Invalid preview fixture asset")
    return variables, files


def sandbox_prefix(bwrap, terraform, mirror, workspace):
    command = [str(bwrap), "--unshare-all", "--unshare-user", "--unshare-net", "--die-with-parent",
               "--new-session", "--cap-drop", "ALL", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"]
    for path in ("/lib", "/lib64", "/usr/lib"):
        if Path(path).is_dir():
            command.extend(("--ro-bind", path, path))
    command.extend(("--bind", str(workspace), "/work", "--ro-bind", str(mirror), "/providers",
                    "--ro-bind", str(terraform), "/bin/terraform", "--chdir", "/work"))
    environment = {"PATH": "/bin", "HOME": "/tmp", "TMPDIR": "/tmp", "TF_IN_AUTOMATION": "1",
                   "TF_INPUT": "0", "TF_CLI_CONFIG_FILE": "/work/preview.tfrc", "CHECKPOINT_DISABLE": "1",
                   "AWS_EC2_METADATA_DISABLED": "true", "AWS_ACCESS_KEY_ID": "preview",
                   "AWS_SECRET_ACCESS_KEY": "preview", "GOMAXPROCS": "2"}
    for key, value in environment.items():
        command.extend(("--setenv", key, value))
    return [*command, "/bin/terraform"]


def read_output(stream):
    stream.seek(0)
    data = stream.read(MAX_OUTPUT_BYTES + 1)
    if len(data) <= MAX_OUTPUT_BYTES:
        return data.decode("utf-8", errors="replace")
    tail_size = 32 * 1024
    stream.seek(-tail_size, os.SEEK_END)
    head = data[:MAX_OUTPUT_BYTES - tail_size].decode("utf-8", errors="replace")
    tail = stream.read().decode("utf-8", errors="replace")
    return f"{head}\n[Terraform output truncated]\n{tail}"


def child_limits():
    resource.setrlimit(resource.RLIMIT_FSIZE, (8 * 1024 * 1024, 8 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def terraform_command(prefix, arguments, timeout):
    with TemporaryFile() as stdout, TemporaryFile() as stderr:
        process = subprocess.Popen([*prefix, *arguments], env={"PATH": os.defpath}, start_new_session=True,
                                   stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, preexec_fn=child_limits)
        try:
            status = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            status = None
        return status, read_output(stdout), read_output(stderr)


def text_diagnostics(output):
    headers = list(HEADER.finditer(output))[:40]
    values = []
    for index, match in enumerate(headers):
        end = headers[index + 1].start() if index + 1 < len(headers) else len(output)
        detail = output[match.end():end].strip()
        location = LOCATION.search(detail)
        values.append(diagnostic(match[1].lower(), match[2], detail,
                                 location[1] if location else None, int(location[2]) if location else None))
    return values


def native_validation(prefix):
    code, json_stdout, _ = terraform_command(prefix, ("validate", "-no-color", "-json"), 20)
    plain_code, stdout, stderr = terraform_command(prefix, ("validate", "-no-color"), 12)
    values = []
    try:
        messages = json.loads(json_stdout).get("diagnostics", [])
        for message in messages[:40]:
            location = message.get("range") or {}
            start = location.get("start") or {}
            values.append(diagnostic(message["severity"], message["summary"], message.get("detail", ""),
                                     location.get("filename"), start.get("line"), start.get("column")))
    except (ValueError, KeyError, TypeError, AttributeError):
        values = text_diagnostics(stderr)
    if code is None or plain_code is None:
        error = "source_plan_timeout"
    else:
        error = "source_syntax_unverified" if code == 0 else "source_syntax_invalid"
    return result(stdout=stdout, stderr=stderr, diagnostics=values, error=error)


def plan(files, bwrap, terraform, mirror, fixture):
    validate_source_files(files)
    aws, invalid_syntax, rejected = source_policy(files)
    if rejected:
        return result(diagnostics=[rejected], error="source_policy_rejected")
    with TemporaryDirectory(prefix="albatross-source-preview-") as scratch:
        workspace = Path(scratch)
        for item in files:
            (workspace / item["path"]).write_bytes(item["content"].encode("utf-8"))
        (workspace / "preview.tfrc").write_text(CLI_CONFIG, encoding="utf-8")
        prefix = sandbox_prefix(bwrap, terraform, mirror, workspace)
        if invalid_syntax:
            return native_validation(prefix)
        variables, assets = fixture
        for name, content in assets.items():
            path = workspace / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode("utf-8"))
        if variables:
            (workspace / "preview.tfvars.json").write_text(json.dumps(variables), encoding="utf-8")
        if aws:
            (workspace / PREVIEW_OVERRIDE).write_text(json.dumps({"provider": {"aws": AWS_OVERRIDE}}), encoding="utf-8")
        code, stdout, stderr = terraform_command(prefix, ("init", "-backend=false", "-input=false", "-no-color"), 22)
        if code != 0:
            return result(stdout=stdout, stderr=stderr, diagnostics=text_diagnostics(stderr),
                          error="source_plan_timeout" if code is None else "source_init_failed")
        arguments = (*PLAN_COMMAND, "-var-file=preview.tfvars.json") if variables else PLAN_COMMAND
        code, stdout, stderr = terraform_command(prefix, arguments, 55)
        error = "source_plan_timeout" if code is None else "source_plan_failed"
        return result("ready" if code in {0, 2} else "failed", stdout=stdout, stderr=stderr,
                      diagnostics=text_diagnostics(f"{stderr}\n{stdout}"), error=None if code in {0, 2} else error)


def serve_request(connection, bwrap, terraform, mirror, common_fixture, stack_fixtures):
    connection.settimeout(5)
    with connection.makefile("rb") as stream:
        raw = stream.readline(MAX_MESSAGE_BYTES + 1)
    try:
        if not raw.endswith(b"\n") or len(raw) > MAX_MESSAGE_BYTES:
            raise ValueError("Invalid preview message")
        request = json.loads(raw)
        if not isinstance(request, dict) or set(request) != {"files", "stack_id"}:
            raise ValueError("Invalid preview request")
        stack_id = request["stack_id"]
        if not isinstance(stack_id, str) or not STACK_NAME.fullmatch(stack_id):
            raise ValueError("Invalid preview stack")
        fixture = common_fixture if stack_fixtures is None else stack_fixtures.get(stack_id)
        response = (plan(request["files"], bwrap, terraform, mirror, fixture) if fixture is not None
                    else result(error="source_worker_fixture_missing"))
    except (ValueError, RecursionError):
        response = result(error="source_worker_request_invalid")
    except (OSError, subprocess.SubprocessError):
        response = result(error="source_worker_unavailable")
    payload = json.dumps(response, ensure_ascii=False).encode("utf-8")
    if len(payload) >= MAX_RESPONSE_BYTES:
        payload = json.dumps(result(error="source_worker_output_too_large")).encode("utf-8")
    connection.sendall(payload + b"\n")


def terminate_worker(_signal, _frame):
    raise SystemExit(0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--provider-mirror", type=Path, required=True)
    fixtures = parser.add_mutually_exclusive_group()
    fixtures.add_argument("--fixtures", type=Path)
    fixtures.add_argument("--fixtures-dir", type=Path)
    parser.add_argument("--terraform", type=Path, default=Path("/usr/bin/terraform"))
    parser.add_argument("--bwrap", type=Path, default=Path("/usr/bin/bwrap"))
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error("Run the preview worker as an unprivileged user")
    fixture = read_fixtures(args.fixtures)
    stack_fixtures = None
    if args.fixtures_dir:
        stack_fixtures = {path.stem: read_fixtures(path) for path in args.fixtures_dir.glob("*.json")
                          if STACK_NAME.fullmatch(path.stem)}
        if not stack_fixtures:
            parser.error("The fixture directory must contain at least one registered stack's JSON fixture")
    terraform, bwrap = args.terraform.resolve(strict=True), args.bwrap.resolve(strict=True)
    mirror = args.provider_mirror.resolve(strict=True)
    if not mirror.is_dir() or not all(path.is_file() and os.access(path, os.X_OK) for path in (terraform, bwrap)):
        parser.error("The worker requires a local provider mirror and executable Terraform and bubblewrap binaries")
    signal.signal(signal.SIGTERM, terminate_worker)
    os.umask(0o077)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(os.fspath(args.socket))
        identity = args.socket.lstat()
        try:
            listener.listen(1)
            while True:
                connection, _ = listener.accept()
                with connection:
                    try:
                        serve_request(connection, bwrap, terraform, mirror, fixture, stack_fixtures)
                    except OSError:
                        continue
        except KeyboardInterrupt:
            pass
        finally:
            try:
                current = args.socket.lstat()
                if stat.S_ISSOCK(current.st_mode) and (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino):
                    args.socket.unlink()
            except FileNotFoundError:
                pass


if __name__ == "__main__":
    main()
