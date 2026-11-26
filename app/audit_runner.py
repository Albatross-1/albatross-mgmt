import io
import json
import os
import re
import shlex
import signal
import subprocess
import tarfile
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import TypeAdapter

from .audit_models import AuditRun, NodeId, NodeSettings, Observation, Revision

PLAYBOOK_FILES = ("audit.yml", "recheck.yml", "files/audit_node.py")
KISA_FILES = ("tasks/kisa-stage.yml", "files/kisa_controls.py", "files/kisa_controls.json")


class AuditUnavailable(Exception):
    pass


@dataclass(frozen=True)
class AuditSettings:
    revision: str
    repo: Path
    nodes: dict[str, NodeSettings]
    known_hosts: Path
    private_key: Path | None

    def git(self, *args, timeout: int = 10) -> bytes:
        try:
            proc = subprocess.run(
                ["git", "-c", f"safe.directory={self.repo}", "-C", str(self.repo), *args],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=timeout,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
                check=True,
            )
        except (OSError, subprocess.SubprocessError):
            raise AuditUnavailable("설정한 Git 저장소 또는 고정 커밋을 확인하세요.") from None
        return proc.stdout

    def audit_files(self) -> tuple[str, ...]:
        present = []
        for path in KISA_FILES:
            try:
                self.git("cat-file", "-e", f"{self.revision}:{path}")
                present.append(path)
            except AuditUnavailable:
                continue
        if present and len(present) != len(KISA_FILES):
            raise AuditUnavailable("고정 커밋의 KISA 점검 파일 세트가 불완전합니다.")
        return PLAYBOOK_FILES + tuple(present)

    def catalog_ready(self) -> bool:
        try:
            self.audit_files()
            for path in PLAYBOOK_FILES:
                self.git("cat-file", "-e", f"{self.revision}:{path}")
        except AuditUnavailable:
            return False
        return True

    def sync(self):
        if not self.catalog_ready():
            self.git("fetch", "--no-tags", "origin", self.revision, timeout=45)
        if not self.catalog_ready():
            raise AuditUnavailable("고정 커밋에 점검 파일이 없습니다.")


def vmware_nodes() -> dict[str, NodeSettings]:
    registry = os.getenv("MGMT_AUDIT_VMWARE_NODES")
    if not registry:
        return {}
    try:
        return TypeAdapter(dict[NodeId, NodeSettings]).validate_json(Path(registry).read_bytes())
    except (OSError, ValueError, TypeError):
        raise AuditUnavailable("VMware 노드 인벤토리 파일을 확인하세요.") from None


def load_settings() -> AuditSettings:
    required = {
        name: os.getenv(name)
        for name in ("MGMT_AUDIT_REVISION", "MGMT_AUDIT_REPO", "MGMT_AUDIT_NODES", "MGMT_AUDIT_KNOWN_HOSTS")
    }
    if not all(required.values()):
        raise AuditUnavailable("점검 저장소, 고정 커밋, 대상 인벤토리와 SSH 호스트 키를 설정하세요.")
    try:
        revision = TypeAdapter(Revision).validate_python(required["MGMT_AUDIT_REVISION"])
        repo = Path(required["MGMT_AUDIT_REPO"]).resolve(strict=True)
        node_registry = TypeAdapter(dict[NodeId, NodeSettings])
        nodes = node_registry.validate_json(
            Path(required["MGMT_AUDIT_NODES"]).read_bytes(),
        )
        local_nodes = vmware_nodes()
        if nodes.keys() & local_nodes.keys():
            raise ValueError
        nodes.update(local_nodes)
        known_hosts = Path(required["MGMT_AUDIT_KNOWN_HOSTS"]).resolve(strict=True)
        private_key_value = os.getenv("MGMT_AUDIT_SSH_KEY")
        private_key = Path(private_key_value).resolve(strict=True) if private_key_value else None
        if not repo.is_dir() or not known_hosts.is_file() or (private_key is not None and not private_key.is_file()):
            raise ValueError
    except (OSError, ValueError, TypeError):
        raise AuditUnavailable("CCE 대상 인벤토리 또는 SSH 설정 파일을 확인하세요.") from None
    return AuditSettings(revision, repo, nodes, known_hosts, private_key)


def write_inventory(path: Path, run: AuditRun, node: NodeSettings, settings: AuditSettings):
    ssh_args = [
        "-o", "StrictHostKeyChecking=yes",
        "-o", f"UserKnownHostsFile={settings.known_hosts}",
        "-o", f"HostKeyAlias={run.node_id}",
        "-o", "BatchMode=yes",
        "-o", "PreferredAuthentications=publickey",
        "-o", "ForwardAgent=no",
    ]
    if settings.private_key:
        identity = path.parent / "identity"
        identity.write_bytes(settings.private_key.read_bytes())
        identity.chmod(0o600)
        ssh_args.extend(["-i", str(identity), "-o", "IdentitiesOnly=yes"])

    payload = {"all": {"hosts": {"target": {
        "ansible_connection": "ssh",
        "ansible_host": str(node.address),
        "ansible_user": node.ssh_user,
        "ansible_port": node.ssh_port,
        "ansible_ssh_common_args": shlex.join(ssh_args),
        "albatross_report_path": str(path.parent / "report.json"),
        "albatross_audit_scope": run.audit_scope,
        "albatross_scap": node.scap.model_dump() if node.scap else {},
    }}}}
    path.write_text(json.dumps(payload), encoding="utf-8")


def collect_report(run: AuditRun, node: NodeSettings, settings: AuditSettings) -> Observation:
    if os.name != "posix":
        raise AuditUnavailable("Ansible 점검 워커는 Linux MGMT에서 실행하세요.")
    if run.revision != settings.revision or not re.fullmatch(r"[0-9a-f]{40}", run.revision):
        raise AuditUnavailable("점검 커밋이 변경되었습니다. 현재 버전으로 다시 요청하세요.")

    with TemporaryDirectory(prefix="albatross-audit-") as directory:
        root = Path(directory)
        archive = settings.git("archive", "--format=tar", run.revision, *settings.audit_files())
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(root, filter="data")
        inventory = root / "inventory.yml"
        write_inventory(inventory, run, node, settings)
        config = root / "ansible.cfg"
        config.write_text(
            "[defaults]\nhost_key_checking = True\ninterpreter_python = auto_silent\n"
            "[ssh_connection]\nssh_args = -o ControlMaster=no\n",
            encoding="utf-8",
        )
        env = {
            key: value for key, value in os.environ.items()
            if not key.startswith("ANSIBLE_") and key != "MGMT_DB_DSN"
        }
        env["ANSIBLE_CONFIG"] = str(config)
        playbook = "recheck.yml" if run.kind == "repair" else "audit.yml"
        timeout = 420 if run.kind == "repair" else 180
        try:
            with subprocess.Popen(
                ["ansible-playbook", "-i", str(inventory), str(root / playbook)],
                cwd=root, env=env, start_new_session=True, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            ) as proc:
                try:
                    status = proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    raise AuditUnavailable("Ansible 작업 시간이 초과되었습니다. 대상 상태를 확인하세요.") from None
            if status:
                raise AuditUnavailable("Ansible 작업에 실패했습니다. SSH 호스트 키, 연결과 sudo 권한을 확인하세요.")
            evidence = (root / "report.json").read_bytes()
            report = Observation.model_validate_json(evidence)
            if report.audit_scope != run.audit_scope:
                raise AuditUnavailable("고정된 점검 스크립트가 선택한 점검 범위의 결과를 반환하지 않았습니다.")
            return report.model_copy(update={"address": node.address})
        except (OSError, ValueError):
            raise AuditUnavailable("점검 워커 실행 환경 또는 결과 파일을 확인하세요.") from None
