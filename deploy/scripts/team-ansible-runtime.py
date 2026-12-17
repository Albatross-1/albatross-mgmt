"""Apply a released image and launcher to an existing host Ansible worker."""

import argparse
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import pwd
import re
import runpy
import shlex
import shutil
import sqlite3
import stat
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
import time


# Must match the worker's queue deadline. This standalone updater runs
# before the candidate worker has been validated, so it cannot import it.
RECOVERY_QUEUE_AGE = timedelta(minutes=2)
WORKER = "albatross-ansible-web.service"
SSM = "albatross-ssm-paths.service"
WORKER_ENV = Path("/etc/albatross/ansible-web.env")
WORKER_UNIT = Path("/etc/systemd/system") / WORKER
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
    additional = ("api/app/stack_state.py",) if (source / "api/app/stack_state.py").is_file() else ()
    for name in (*RUNTIME_FILES, *additional):
        path = source / name
        if path.resolve(strict=True) != path:
            raise RolloutError(f"릴리스 실행기 파일에 심볼릭 링크가 있습니다 ({name}).")
        regular_file(path)
        values[name] = path.read_bytes()
    return values


def verify_release(destination, packages):
    command([
        "/usr/bin/python3.12", "-IB", "-c",
        "import json,runpy,sys;sys.path[:0]=json.loads(sys.argv[1])\nfor source in sys.argv[2:]: runpy.run_path(source)",
        json.dumps([str(destination / "api"), str(destination / "deploy"), *packages]), str(destination / WORKER_PATH),
        str(destination / "deploy/sync-terraform.py"), str(destination / "deploy/scripts/ssm-transport.py"),
        str(destination / "deploy/scripts/github-release-assets.py"),
    ], "릴리스의 호스트 Ansible 실행기를 Python 3.12로 불러올 수 없습니다.")


def installed_release(source, releases, version, packages):
    files = release_files(source)
    destination = releases / version
    if destination.exists() or destination.is_symlink():
        secure_directory(destination, 0o755)
        if release_files(destination) != files:
            raise RolloutError("이미 설치한 릴리스와 받은 Ansible 실행기 파일이 다릅니다.")
        verify_release(destination, packages)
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
            verify_release(stage, packages)
            stage.rename(destination)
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
    ], "릴리스 이미지에서 Ansible과 SSH 클라이언트를 실행할 수 없습니다.", timeout=90)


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
            deployments = connection.execute(
                "SELECT 1 FROM deployments WHERE status IN ('queued', 'running') LIMIT 1"
            ).fetchone()
            recovery_schema = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovery_runs'"
            ).fetchone()
            recovery = recovery_schema and connection.execute(
                """SELECT 1 FROM recovery_runs WHERE status='running'
                   OR (status IN ('queued', 'auto_queued') AND (created_at IS NULL OR created_at>=?)) LIMIT 1""",
                ((datetime.now(UTC) - RECOVERY_QUEUE_AGE).isoformat(),),
            ).fetchone()
            drill_schema = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovery_drills'"
            ).fetchone()
            drilling = drill_schema and connection.execute(
                """SELECT 1 FROM recovery_drills WHERE status='running' OR
                   (status='queued' AND created_at>=?) LIMIT 1""",
                ((datetime.now(UTC) - RECOVERY_QUEUE_AGE).isoformat(),),
            ).fetchone()
            if deployments or recovery or drilling:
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
        self.deploy = getattr(args, "deploy_dir", None)
        self.ansible_source_mode = getattr(args, "ansible_source_mode", None)
        self.worktree_source = getattr(args, "worktree_source", None)
        self.docker = getattr(args, "docker", None)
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

    def automatic_settings(self):
        deploy = self.deploy
        if not deploy or not (self.source / "api/app/stack_state.py").is_file():
            return None
        helpers = runpy.run_path(str(deploy / "scripts/compose_settings.py"))
        env_file = deploy / ".env"
        env = helpers["read"](env_file)
        profile = helpers["monitoring_settings"](env_file, env)
        expected = helpers["ops_path"](env_file, env)
        if expected != self.ops:
            raise RolloutError("웹과 호스트 실행기의 운영 폴더가 일치해야 합니다.")
        defaults = {
            "MGMT_ANSIBLE_WEB_STATE_HOST": self.ops / "ansible-workspace",
            "MGMT_TERRAFORM_RUN_HOST": self.ops / "terraform/runs",
        }
        paths = {key: (deploy / (helpers["value"](env.get(key, "")) or default)).resolve()
                 for key, default in defaults.items()}
        run_dir = helpers["value"](env.get("MGMT_TERRAFORM_RUN_DIR", "")) or "/srv/team-terraform/runs"
        if run_dir == "/var/lib/albatross-terraform":
            host_run_dir = paths["MGMT_TERRAFORM_RUN_HOST"]
        elif Path(run_dir).is_relative_to("/srv/team-terraform") and ".." not in Path(run_dir).parts:
            host_run_dir = self.ops / "terraform" / Path(run_dir).relative_to("/srv/team-terraform")
        else:
            raise RolloutError("웹과 Ansible에서 사용할 Terraform 잠금 경로를 확인하세요.")
        info = self.ops.stat()
        uid = int(helpers["value"](env.get("MGMT_UID", "")) or info.st_uid)
        gid = int(helpers["value"](env.get("MGMT_GID", "")) or info.st_gid)
        return {
            "checkout": str(deploy.parent), "run_dir": str(host_run_dir),
            "workspace": str(paths["MGMT_ANSIBLE_WEB_STATE_HOST"]), "uid": f"{uid}:{gid}",
            "aws_home": profile["aws_home"], "aws_profile": profile["aws_profile"],
        }

    def release_source(self, destination):
        checkout = self.source / "ansible/deployment"
        if not (checkout / "deploy.yml").is_file():
            raise RolloutError("팀 릴리스의 Ansible 배포 소스가 없습니다.")
        script = destination / "api/app/ansible_workflow.py"
        revision = command([
            "/usr/bin/python3.12", "-IB", "-c",
            "import runpy,sys; from pathlib import Path; m=runpy.run_path(sys.argv[1]); "
            "print(m['digest'](m['deployment_source'](Path(sys.argv[2]))))",
            str(script), str(checkout),
        ], "팀 Ansible 배포 소스를 확인하지 못했습니다.").strip()
        return {"ansible_source": str(checkout), "source_revision": revision}

    def source_settings(self, destination, config):
        if self.ansible_source_mode == "worktree":
            if self.worktree_source is None or not self.worktree_source.is_absolute():
                raise RolloutError("API에 마운트한 Ansible 작업 트리의 절대 경로가 필요합니다.")
            source = self.worktree_source.resolve()
            if source.parts[-2:] != ("ansible", "deployment") or not (source / "deploy.yml").is_file():
                raise RolloutError("API에서 사용할 Git 체크아웃의 ansible/deployment 폴더를 마운트하세요.")
            return {"ansible_source": str(source), "worktree": True, "managed_release_source": False}
        if self.ansible_source_mode == "release":
            return {**self.release_source(destination), "worktree": False, "managed_release_source": True}
        return self.release_source(destination) if config.get("managed_release_source") else {}

    def bootstrap_changes(self, automatic):
        config_file = self.ops / "ansible-web.json"
        files = (config_file, WORKER_ENV, WORKER_UNIT)
        if any(path.exists() or path.is_symlink() for path in files):
            return []
        operator = pwd.getpwuid(self.ops.stat().st_uid)
        if not operator.pw_uid:
            raise RolloutError("운영 디렉터리의 일반 사용자 소유자를 확인하세요.")
        workspace = Path(automatic.pop("workspace"))
        with idle_workspace(workspace):
            pass
        destination = installed_release(self.source, self.releases, self.version, [])
        uid = automatic.pop("uid")
        docker = self.docker
        check_image(docker, self.image, uid)
        config = {
            "controller_user": operator.pw_name, "controller_home": operator.pw_dir,
            "container_uid": uid, "docker": docker, "ansible_image": self.image,
            "ops": str(self.ops), "workspace_state": str(workspace),
            "console_dir": str(Path(automatic["run_dir"]) / "deployment-console"),
            "managed_release_source": True,
            "artifacts": str(self.ops / "artifacts"), "web_build": str(self.ops / "artifacts/example-fe/dist"),
            "api_source": str(self.ops / "artifacts/example-be"), "stacks": {}, "automatic": automatic,
        }
        config.update(self.source_settings(destination, config))
        environment = update_env("", {
            "ALBATROSS_ANSIBLE_CONFIG": config_file, "ALBATROSS_ANSIBLE_WORKER": destination / WORKER_PATH,
            "PYTHONPATH": destination / "api",
        })
        values = (json.dumps(config, indent=2) + "\n", environment, (self.source / "deploy/scripts" / WORKER).read_text())
        return [dict(path=str(path), before=None, after=value, uid=0, gid=0, mode=0o644 if path == WORKER_UNIT else 0o600)
                for path, value in zip(files, values, strict=True)]

    def prepare(self):
        current = unit(WORKER)
        self.directory.mkdir(mode=0o700)
        try:
            if current is None:
                if automatic := self.automatic_settings():
                    changes = self.bootstrap_changes(automatic)
                    self.save(dict(phase="bootstrap" if changes else "optional", changes=changes))
                    if not changes:
                        if self.ansible_source_mode:
                            raise RolloutError("호스트 Ansible 워커를 등록한 뒤 배포 소스를 변경하세요.")
                        print("기존 Ansible 설정을 확인했습니다. 호스트 서비스를 등록하면 웹에서 사용할 수 있습니다.")
                else:
                    if self.ansible_source_mode:
                        raise RolloutError("호스트 Ansible 워커를 설치한 뒤 배포 소스를 변경하세요.")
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
            if ((automatic := self.automatic_settings()) and "automatic" not in config
                    and Path(automatic["workspace"]) == workspace):
                automatic.pop("workspace")
                automatic.pop("uid")
                config["automatic"] = automatic
            config.update(self.source_settings(destination, config))
            if config.get("ansible_image") != self.image:
                config["ansible_image"] = self.image
            if config != json.loads(config_change["before"]):
                config_change["after"] = json.dumps(config, indent=2, ensure_ascii=False) + "\n"
                changes.append(config_change)
            changes = [change for change in changes if change["before"] != change["after"]]
            self.save(dict(phase="prepared", changes=changes, workspace=str(workspace), environment=str(env_file)))
        except BaseException:
            self.discard()
            raise

    def apply(self):
        saved = self.load()
        if saved["phase"] == "bootstrap":
            self.apply_bootstrap(saved)
            return
        if saved["phase"] in {"optional", "applied", "bootstrapped"} or not saved["changes"]:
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

    def apply_bootstrap(self, saved):
        secure_directory(WORKER_ENV.parent, 0o755)
        if unit(WORKER) or any(Path(change["path"]).exists() or Path(change["path"]).is_symlink()
                               for change in saved["changes"]):
            raise RolloutError("준비 이후 호스트 Ansible 설정이 생겼습니다. 기존 설정을 확인하세요.")
        saved["phase"] = "bootstrapping"
        self.save(saved)
        try:
            for change in saved["changes"]:
                path = Path(change["path"])
                with path.open("x", encoding="utf-8") as output:
                    output.write(change["after"])
                    os.fchmod(output.fileno(), change["mode"])
            command(["systemctl", "daemon-reload"], "Ansible 서비스 등록을 읽을 수 없습니다.")
            self.service(WORKER, "enable")
            self.start_services([WORKER])
            saved["phase"] = "bootstrapped"
            self.save(saved)
        except BaseException:
            self.restore_bootstrap(saved)
            raise

    def restore_bootstrap(self, saved):
        if unit(WORKER):
            self.service(WORKER, "stop")
            self.service(WORKER, "disable")
        for change in reversed(saved["changes"]):
            path = Path(change["path"])
            if path.is_file() and not path.is_symlink() and path.read_text(encoding="utf-8") == change["after"]:
                path.unlink()
        command(["systemctl", "daemon-reload"], "이전 Ansible 서비스 설정을 읽을 수 없습니다.")
        saved["phase"] = "restored"
        self.save(saved)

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
        if saved["phase"] in {"bootstrapping", "bootstrapped"}:
            self.restore_bootstrap(saved)
        self.discard()

    def finish(self):
        if self.record.exists() and self.load()["phase"] in {"applying", "bootstrapping"}:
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
    parser.add_argument("--deploy-dir", type=Path)
    parser.add_argument("--ansible-source-mode", choices=("worktree", "release"))
    parser.add_argument("--worktree-source", type=Path)
    parser.add_argument("--docker")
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
