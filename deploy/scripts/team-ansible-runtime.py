"""Apply a released image and launcher to an existing host Ansible worker."""

import argparse
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import stat
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
import time


WORKER = "albatross-ansible-web.service"
SSM = "albatross-ssm-paths.service"
RUNTIME = Path("/usr/local/lib/albatross/ansible-runtime")
WORKER_PATH = "deploy/scripts/ansible-web-worker.py"
RUNTIME_FILES = (
    WORKER_PATH,
    "deploy/scripts/ssm-transport.py",
    "deploy/scripts/github-release-assets.py",
    "deploy/scripts/web-deploy-ansible.cfg",
    "deploy/scripts/example-service-lifecycle.yml",
    "deploy/sync-terraform.py",
    "deploy/ssh_enrollment.py",
    "api/app/__init__.py",
    "api/app/ansible_workflow.py",
    "api/app/deployment_console.py",
)
ENV_KEYS = ("ALBATROSS_ANSIBLE_WORKER", "ALBATROSS_ANSIBLE_CONFIG", "PYTHONPATH")
COMPONENT = re.compile(r"[A-Za-z0-9_.-]{1,128}")
VERSION = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)*)?")
IMAGE = re.compile(
    r"(?:localhost|[a-z0-9-]+(?:\.[a-z0-9-]+)+)(?::[0-9]{1,5})?(?:/[a-z0-9][a-z0-9._-]*)+"
    rf"(?:@sha256:[a-f0-9]{{64}}|:{VERSION.pattern})"
)


class RolloutError(RuntimeError):
    pass


class Busy(RolloutError):
    pass


def command(arguments, reason, timeout=30):
    try:
        return subprocess.run(
            arguments, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, check=True, text=True, timeout=timeout,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise RolloutError(reason) from None


def unit(name):
    result = subprocess.run(
        ["systemctl", "show", "--no-pager", "--property=LoadState", "--property=ActiveState",
         "--property=EnvironmentFiles", "--property=ExecStart", name],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, timeout=10, check=False,
    )
    values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if values.get("LoadState") == "not-found":
        return None
    if result.returncode or values.get("LoadState") != "loaded":
        raise RolloutError(f"호스트 서비스 설정을 읽을 수 없습니다 ({name}).")
    specifications = " ".join(line.partition("=")[2] for line in result.stdout.splitlines()
                              if line.startswith("EnvironmentFiles="))
    files = re.findall(r"(\S+)\s+\(ignore_errors=(?:yes|no)\)", specifications)
    if values.get("ActiveState") in {"activating", "deactivating"}:
        raise Busy(f"호스트 서비스가 전환 중입니다 ({name}).")
    return values["ActiveState"] in {"active", "reloading"}, [Path(p.lstrip("-")) for p in files], values.get("ExecStart", "")


def env_assignment(line):
    match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", line.rstrip("\r\n"))
    if match is None or match[1] not in ENV_KEYS:
        return None
    values = shlex.split(match[2], comments=False, posix=True)
    if len(values) > 1:
        raise RolloutError("Ansible 워커 환경 파일의 경로 형식을 확인하세요.")
    return match[1], values[0] if values else ""


def update_env(original, replacements):
    lines = original.splitlines(keepends=True)
    last = {}
    for index, line in enumerate(lines):
        if found := env_assignment(line):
            last[found[0]] = index, found[1]
    for key, value in replacements.items():
        value = str(value)
        # The example-app deploy receiver also reads the installed EnvironmentFile directly.
        if not re.fullmatch(r"[A-Za-z0-9_./:-]+", value):
            raise RolloutError("워커 실행기 경로에 공백이나 지원하지 않는 문자가 있습니다.")
        if key in last:
            index, old = last[key]
            if old != value:
                lines[index] = f"{key}={value}\n"
        else:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines.append(f"{key}={value}\n")
    return "".join(lines)


def absolute(value):
    path = Path(value)
    if not value or not path.is_absolute():
        raise RolloutError("Ansible 워커에 등록한 경로는 절대 경로여야 합니다.")
    return path.resolve(strict=True)


def regular_file(path):
    info = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):
        raise RolloutError(f"일반 파일을 읽을 수 없습니다 ({path.name}).")
    return info


def snapshot(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as reader:
        info = os.fstat(reader.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise RolloutError(f"일반 파일을 읽을 수 없습니다 ({path.name}).")
        return dict(path=str(path), before=reader.read().decode("utf-8"),
                    mode=stat.S_IMODE(info.st_mode), uid=info.st_uid, gid=info.st_gid)


def replace(path, value, mode, uid, gid):
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(value.encode("utf-8"))
            handle.flush()
            os.fchown(handle.fileno(), uid, gid)
            os.fchmod(handle.fileno(), mode)
            os.fsync(handle.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def secure_directory(path, mode=0o700):
    path.mkdir(mode=mode, exist_ok=True)
    info = path.stat(follow_symlinks=False)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
        raise RolloutError(f"Ansible 실행기 보관 경로의 소유자와 쓰기 권한을 확인하세요 ({path}).")
    return path


def release_files(source):
    values = {}
    for name in RUNTIME_FILES:
        path = source / name
        if path.resolve(strict=True) != path:
            raise RolloutError(f"릴리스 실행기 파일에 심볼릭 링크가 있습니다 ({name}).")
        regular_file(path)
        values[name] = path.read_bytes()
    return values


def installed_release(source, releases, version, packages):
    files = release_files(source)
    destination = releases / version
    if destination.exists() or destination.is_symlink():
        secure_directory(destination, 0o755)
        if release_files(destination) != files:
            raise RolloutError("이미 설치한 릴리스와 받은 Ansible 실행기 파일이 다릅니다.")
    else:
        with TemporaryDirectory(dir=releases) as temporary:
            stage = Path(temporary) / "runtime"
            stage.mkdir()
            stage.chmod(0o755)
            for name, data in files.items():
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                target.chmod(0o644)
            for folder in (p for p in stage.rglob("*") if p.is_dir()):
                folder.chmod(0o755)
            stage.rename(destination)
    command([
        "/usr/bin/python3.12", "-IB", "-c",
        "import json,runpy,sys;sys.path[:0]=json.loads(sys.argv[1])\nfor source in sys.argv[2:]: runpy.run_path(source)",
        json.dumps([str(destination / "api"), str(destination / "deploy"), *packages]), str(destination / WORKER_PATH),
        str(destination / "deploy/sync-terraform.py"), str(destination / "deploy/scripts/ssm-transport.py"),
        str(destination / "deploy/scripts/github-release-assets.py"),
    ], "릴리스의 호스트 Ansible 실행기를 Python 3.12로 불러올 수 없습니다.")
    return destination


def check_image(docker, image, uid):
    if not Path(docker).is_absolute() or not re.fullmatch(r"[0-9]+:[0-9]+", uid):
        raise RolloutError("Ansible 워커의 Docker 경로와 실행 UID/GID를 확인하세요.")
    command([docker, "image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", image],
            "이 릴리스의 Ansible 실행 이미지를 먼저 받아야 합니다.")
    command([
        docker, "run", "--rm", "--pull", "never", "--network", "none", "--read-only",
        "--tmpfs", "/tmp:rw,nosuid,nodev,mode=1777,size=32m", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--user", uid, "--env", "HOME=/tmp",
        "--entrypoint", "/bin/sh", image, "-ec", "command -v ssh >/dev/null && ansible-playbook --version",
    ], "릴리스 이미지에서 Ansible과 SSH 클라이언트를 실행할 수 없습니다.")


@contextmanager
def idle_workspace(path, lock=False):
    database = path / "workspace.sqlite3"
    if not database.exists():
        yield
        return
    try:
        mode = "rw" if lock else "ro"
        with closing(sqlite3.connect(database.resolve().as_uri() + f"?mode={mode}", uri=True, timeout=2)) as connection:
            if lock:
                connection.execute("BEGIN IMMEDIATE")
            if connection.execute("SELECT 1 FROM deployments WHERE status IN ('queued', 'running') LIMIT 1").fetchone():
                raise Busy("Ansible 작업이 대기 중이거나 실행 중입니다. 완료 후 다시 업데이트하세요.")
            yield
    except sqlite3.OperationalError as error:
        if error.sqlite_errorcode in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
            raise Busy("Ansible 작업 저장소가 사용 중입니다. 완료 후 다시 업데이트하세요.") from None
        raise RolloutError("기존 Ansible 작업 상태를 확인할 수 없어 워커 갱신을 중단합니다.") from None
    except sqlite3.Error:
        raise RolloutError("기존 Ansible 작업 상태를 확인할 수 없어 워커 갱신을 중단합니다.") from None


def write_change(change, key):
    path = Path(change["path"])
    current = snapshot(path)["before"]
    if current not in (change["before"], change["after"]):
        raise RolloutError(f"업데이트 중 워커 설정이 바뀌었습니다 ({path.name}).")
    if current != change[key]:
        replace(path, change[key], change["mode"], change["uid"], change["gid"])


class Rollout:
    def __init__(self, args, runtime=RUNTIME):
        if (not VERSION.fullmatch(args.version) or not args.transaction.is_absolute()
                or args.transaction.name in (".", "..") or not COMPONENT.fullmatch(args.transaction.name)):
            raise RolloutError("릴리스 버전과 갱신 작업 경로를 확인하세요.")
        if not IMAGE.fullmatch(args.image):
            raise RolloutError("Ansible 실행 이미지를 레지스트리 주소와 릴리스 버전으로 지정하세요.")
        if not args.release_root.is_absolute():
            raise RolloutError("릴리스 소스의 절대 경로가 필요합니다.")
        self.source = args.release_root.resolve()
        self.ops = absolute(str(args.ops_dir))
        self.image = args.image
        self.version = args.version
        secure_directory(runtime.parent, 0o755)
        secure_directory(runtime, 0o755)
        self.releases = secure_directory(runtime / "releases", 0o755)
        self.transactions = secure_directory(runtime / "transactions")
        self.directory = self.transactions / args.transaction.name
        self.record = self.directory / "worker.json"

    def save(self, data):
        replace(self.record, json.dumps(data, ensure_ascii=False), 0o600, os.geteuid(), os.getegid())

    def load(self):
        if not self.record.is_file():
            raise RolloutError("Ansible 워커 갱신을 먼저 준비하세요.")
        secure_directory(self.directory)
        return json.loads(self.record.read_text(encoding="utf-8"))

    def prepare(self):
        current = unit(WORKER)
        self.directory.mkdir(mode=0o700)
        try:
            if current is None:
                self.save(dict(phase="optional", changes=[]))
                print("호스트 Ansible 워커가 설치되지 않은 VM입니다.")
                return
            _, files, executable = current
            if len(files) != 1 or not all(key in executable for key in ENV_KEYS[:2]):
                raise RolloutError("설치된 Ansible 워커의 실행 명령과 EnvironmentFile을 확인하세요.")
            env_file = absolute(str(files[0]))
            env_change = snapshot(env_file)
            settings = dict(found for line in env_change["before"].splitlines() if (found := env_assignment(line)))
            config_file = absolute(settings.get("ALBATROSS_ANSIBLE_CONFIG", ""))
            config_change = snapshot(config_file)
            config = json.loads(config_change["before"])
            if absolute(config["ops"]) != self.ops:
                raise RolloutError("호스트 Ansible 워커와 Compose가 바라보는 운영 경로가 다릅니다.")
            workspace = absolute(config["workspace_state"])
            with idle_workspace(workspace):
                pass
            # Retain dependencies already selected by this VM without importing its old API source tree.
            packages = [p for p in settings.get("PYTHONPATH", "").split(":")
                        if Path(p).is_absolute() and Path(p).name in {"site-packages", "dist-packages"}]
            destination = installed_release(self.source, self.releases, self.version, packages)
            check_image(config["docker"], self.image, config["container_uid"])
            env_change["after"] = update_env(env_change["before"], {
                "ALBATROSS_ANSIBLE_WORKER": destination / WORKER_PATH,
                "PYTHONPATH": ":".join([str(destination / "api"), *packages]),
            })
            changes = [env_change]
            if config.get("ansible_image") != self.image:
                config["ansible_image"] = self.image
                config_change["after"] = json.dumps(config, indent=2, ensure_ascii=False) + "\n"
                changes.append(config_change)
            changes = [change for change in changes if change["before"] != change["after"]]
            self.save(dict(phase="prepared", changes=changes, workspace=str(workspace), environment=str(env_file)))
        except BaseException:
            self.discard()
            raise

    def apply(self):
        saved = self.load()
        if saved["phase"] in {"optional", "applied"} or not saved["changes"]:
            return
        if saved["phase"] != "prepared":
            raise RolloutError("완료하지 못한 Ansible 워커 갱신을 먼저 복원하세요.")
        before = unit(WORKER)
        if before is None or [absolute(str(path)) for path in before[1]] != [Path(saved["environment"])]:
            raise RolloutError("Ansible 워커의 서비스 설정이 준비 이후 변경됐습니다.")
        related = unit(SSM)
        saved["active"] = [WORKER] if before[0] else []
        if related and related[0] and Path(saved["environment"]) in [p.resolve() for p in related[1]]:
            saved["active"].append(SSM)
        try:
            with idle_workspace(Path(saved["workspace"]), lock=True):
                for change in saved["changes"]:
                    if snapshot(Path(change["path"]))["before"] != change["before"]:
                        raise RolloutError("Ansible 워커 설정이 준비 이후 변경됐습니다.")
                saved["phase"] = "applying"
                self.save(saved)
                if WORKER in saved["active"]:
                    self.service(WORKER, "stop")
                for change in saved["changes"]:
                    write_change(change, "after")
            self.start_services(saved["active"])
            saved["phase"] = "applied"
            self.save(saved)
        except BaseException:
            if saved["phase"] == "applying":
                self.restore(saved)
            raise

    @staticmethod
    def service(name, action):
        command(["systemctl", action, name], f"호스트 서비스 {name} {action} 작업에 실패했습니다.", 120)

    def start_services(self, active):
        if WORKER in active:
            self.service(WORKER, "start")
        if SSM in active:
            self.service(SSM, "restart")
        if active:
            time.sleep(1)
            if not all((state := unit(name)) and state[0] for name in active):
                raise RolloutError("갱신한 호스트 서비스가 정상 기동하지 않았습니다.")

    def restore(self, saved):
        with idle_workspace(Path(saved["workspace"]), lock=True):
            if WORKER in saved["active"]:
                self.service(WORKER, "stop")
            for change in saved["changes"]:
                write_change(change, "before")
        self.start_services(saved["active"])
        saved["phase"] = "restored"
        self.save(saved)

    def rollback(self):
        if not self.record.exists():
            return
        saved = self.load()
        if saved["phase"] in {"applying", "applied"}:
            self.restore(saved)
        self.discard()

    def finish(self):
        if self.record.exists() and self.load()["phase"] == "applying":
            raise RolloutError("완료하지 못한 Ansible 워커 갱신을 먼저 복원하세요.")
        self.discard()

    def discard(self):
        if self.directory.is_dir() and not self.directory.is_symlink():
            shutil.rmtree(self.directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "apply", "rollback", "finish"))
    parser.add_argument("--release-root", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--ops-dir", type=Path, required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--transaction", type=Path, required=True)
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.exit(1, "호스트 Ansible 워커 갱신에는 관리 권한이 필요합니다.\n")
    os.umask(0o077)
    try:
        getattr(Rollout(args), args.action)()
    except Busy as error:
        parser.exit(75, f"{error}\n")
    except RolloutError as error:
        parser.exit(1, f"{error}\n")
    except (KeyError, OSError, ValueError, TypeError, subprocess.SubprocessError):
        parser.exit(1, "호스트 Ansible 워커의 릴리스, 설정 파일과 서비스 상태를 확인하세요.\n")


if __name__ == "__main__":
    main()
