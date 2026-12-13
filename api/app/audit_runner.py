import io
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tarfile
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import TypeAdapter

from .audit_models import (
    AuditProgress, AuditRun, CceCheck, FixDescription, FixResult, NodeId, NodeSettings, Observation, Revision,
    Web16Change, is_dbms,
)
from .audit_source import (
    AuditUnavailable, BranchSource, CceRepository, REPOSITORIES, RepositoryId,
    RepositorySelection, active_source, audit_base_revision, audit_git,
)
from .stack_state import VPC
from .stacks import StackConfig, load_stack_registry

PLAYBOOK_FILES = ("audit.yml", "recheck.yml", "files/audit_node.py")
CONTROL_CATALOG = "files/kisa_controls.json"
FIX_INDEX = "files/cce_unix_fixes.json"
FIX_PIN = "files/cce_unix_revision.txt"
DBMS_FIX_INDEX = "files/cce_dbms_fixes.json"
DBMS_FIX_PIN = "files/cce_dbms_revision.txt"
FIX_HELPER = "files/cce_fix_snapshot.py"
FIX_TASK = "tasks/cce-fix.yml"
KISA_FILES = ("tasks/kisa-stage.yml", "files/kisa_controls.py", CONTROL_CATALOG)
CCE_FILES = ("files/cce_checks.py", "tasks/cce-progress.yml")
SCRIPT_GROUPS = {repository.scope: (repository.directory, repository.prefix) for repository in REPOSITORIES.values()}
WEB16_PLAYBOOK = "remediate-kisa.yml"
WEB16_SCRIPT = "files/remediate_kisa.py"
DEFAULT_AUDIT_KEY = "/run/audit-auth/node_key"
CCE_BASELINE_ENV = "MGMT_CCE_BASELINE_FILE"
# 값이 없으면 조치할 수 없는 CCE-DBMS 기준값.
REQUIRED_BASELINE = {"D-02": ("allowed_roles",), "D-03": ("expiry_roles", "max_password_days"), "D-26": ("required_settings",)}


@dataclass(frozen=True)
class FixSource:
    pin: str
    index: str
    directory: str


FIX_SOURCES: dict[RepositoryId, FixSource] = {
    "unix": FixSource(FIX_PIN, FIX_INDEX, "cce-unix"),
    "dbms": FixSource(DBMS_FIX_PIN, DBMS_FIX_INDEX, "cce-dbms"),
}


def fix_repository(code: str) -> RepositoryId:
    return "dbms" if is_dbms(code) else "unix"


@dataclass(frozen=True)
class AuditSettings:
    revision: str
    repo: Path
    nodes: dict[str, NodeSettings]
    known_hosts: Path
    private_key: Path | None
    source: BranchSource | None = None
    ssm_private_key: Path | None = None

    @property
    def base_revision(self) -> str:
        return self.source.base_revision if self.source else self.revision

    def git(self, *args, timeout: int = 10, data: bytes | None = None, env: dict | None = None) -> bytes:
        return audit_git(self.repo, *args, timeout=timeout, data=data, env=env)

    def controls(self) -> list[dict]:
        try:
            controls = json.loads(self.git("show", f"{self.audit_tree}:{CONTROL_CATALOG}"))
            if not isinstance(controls, list) or any(
                not isinstance(control, dict) or not all(isinstance(control.get(key), str) for key in ("id", "scope", "method"))
                for control in controls
            ):
                raise ValueError
        except ValueError:
            raise AuditUnavailable("고정 커밋의 자동 점검 목록 형식을 확인하세요.") from None
        return controls

    def fix_approval(self, repo_id: RepositoryId = "unix") -> RepositorySelection | None:
        if repo_id not in FIX_SOURCES:
            return None
        name = REPOSITORIES[repo_id].name
        try:
            contents = self.git("show", f"{self.audit_tree}:{FIX_SOURCES[repo_id].pin}").decode("ascii").splitlines()
        except AuditUnavailable:
            return None
        except UnicodeError:
            raise AuditUnavailable(f"{name} 조치 고정 SHA를 확인하세요.") from None
        if len(contents) != 2 or not re.fullmatch(r"[0-9a-f]{40}", contents[0]):
            raise AuditUnavailable(f"{name} 조치 고정 SHA와 브랜치를 확인하세요.")
        self.git("check-ref-format", f"refs/heads/{contents[1]}")
        return RepositorySelection(revision=contents[0], branch=contents[1])

    def fix_pin(self, repo_id: RepositoryId = "unix") -> str | None:
        approval = self.fix_approval(repo_id)
        return approval.revision if approval else None

    def fix_index(self, sha: str, repo_id: RepositoryId = "unix") -> dict:
        with TemporaryDirectory(prefix="albatross-cce-fix-index-") as directory:
            root = Path(directory)
            (root / Path(FIX_HELPER).name).write_bytes(self.git("show", f"{self.audit_tree}:{FIX_HELPER}"))
            (root / Path(FIX_SOURCES[repo_id].pin).name).write_text(sha, encoding="ascii")
            try:
                result = subprocess.run(
                    [sys.executable, str(root / Path(FIX_HELPER).name), "index", sha, str(self.repo),
                     *(["--dbms"] if repo_id == "dbms" else [])],
                    capture_output=True, stdin=subprocess.DEVNULL, timeout=90, check=True,
                )
                return json.loads(result.stdout)
            except (OSError, ValueError, subprocess.SubprocessError):
                raise AuditUnavailable(f"승인한 {REPOSITORIES[repo_id].name} 조치 계약을 읽지 못했습니다.") from None

    def repository_index_entries(self, repository: CceRepository, revision: str, approved: set[bytes]) -> list[bytes]:
        listing = self.git("ls-tree", "-rz", revision, "--", "check/")
        scope_dir = f"files/checks/{repository.directory}/".encode("ascii")
        check_name = re.compile(rb"%s-[0-9]{2}\.sh%s" % (
            repository.prefix.encode("ascii"), rb"|auditd\.sh" if repository.scope == "linux" else b""
        ))
        helper_name = re.compile(rb"(?:cce_result\.sh|lib/[a-z]+\.sh)")
        entries = []
        helpers = []
        for entry in filter(None, listing.split(b"\0")):
            metadata, _, path = entry.partition(b"\t")
            mode, kind, blob = metadata.split()
            if kind != b"blob" or mode not in (b"100644", b"100755") or not path.startswith(b"check/"):
                continue
            relative = path.removeprefix(b"check/")
            record = mode + b" " + blob + b"\t" + scope_dir + relative + b"\0"
            if relative in approved and check_name.fullmatch(relative):
                entries.append(record)
            elif repository.scope == "linux" and helper_name.fullmatch(relative):
                helpers.append(record)
        return entries + helpers if entries else []

    def assemble_checks(self, selections: dict[RepositoryId, RepositorySelection]) -> str:
        base = replace(self, revision=self.base_revision, source=None)
        base_tree = self.git("rev-parse", "--verify", f"{base.audit_tree}^{{tree}}").decode("ascii").strip()
        controls = base.controls()
        changes = []
        empty_scopes = set()
        for repo_id, selection in selections.items():
            repository = REPOSITORIES[repo_id]
            listing = self.git("ls-tree", "-rz", base_tree, "--", f"files/checks/{repository.directory}/")
            for entry in filter(None, listing.split(b"\0")):
                path = entry.partition(b"\t")[2]
                changes.append(b"0 " + b"0" * 40 + b"\t" + path + b"\0")
            approved = {
                f"{control['id']}.sh".encode()
                for control in controls if control["scope"] == repository.scope and control["method"] == "automatic"
            }
            if selection.revision == base.fix_pin(repo_id):
                source = FIX_SOURCES[repo_id]
                fixes = base.fix_index(selection.revision, repo_id)
                if "linux.auditd.service" in fixes["controls"]:
                    approved.add(b"auditd.sh")
                listing = self.git("ls-tree", "-rz", selection.revision, "--", "fix/")
                approved_fixes = {path.encode("ascii") for path in fixes["fix_files"]}
                for entry in filter(None, listing.split(b"\0")):
                    metadata, _, path = entry.partition(b"\t")
                    mode, kind, blob = metadata.split()
                    if path in approved_fixes and kind == b"blob" and mode in (b"100644", b"100755"):
                        changes.append(mode + b" " + blob + f"\tfiles/{source.directory}/".encode() + path + b"\0")
                content = json.dumps({"revision": fixes["revision"], "controls": fixes["controls"]},
                                     ensure_ascii=False).encode()
                blob = self.git("hash-object", "-w", "--stdin", data=content).strip()
                changes.append(b"100644 " + blob + b"\t" + source.index.encode() + b"\0")
            entries = self.repository_index_entries(repository, selection.revision, approved)
            if not entries:
                empty_scopes.add(repository.scope)
            changes.extend(entries)
        # Freeze the available checks in the assembled revision used by the API and worker.
        disabled_defaults = [
            control for control in controls if control["scope"] in empty_scopes and control.get("built_in") is True
        ]
        if disabled_defaults:
            for control in disabled_defaults:
                control["built_in"] = False
            content = json.dumps(controls, ensure_ascii=False).encode()
            blob = self.git("hash-object", "-w", "--stdin", data=content).strip()
            changes.append(b"100644 " + blob + b"\t" + CONTROL_CATALOG.encode() + b"\0")
        with TemporaryDirectory(prefix="albatross-audit-index-") as directory:
            env = {"GIT_INDEX_FILE": str(Path(directory) / "index")}
            self.git("read-tree", base_tree, env=env)
            self.git("update-index", "-z", "--index-info", data=b"".join(changes), env=env)
            tree = self.git("write-tree", env=env).decode("ascii").strip()
        if tree == base_tree:
            return base.revision
        identity = {
            f"GIT_{role}_{key}": value
            for role in ("AUTHOR", "COMMITTER")
            for key, value in (("NAME", "Albatross CCE"), ("EMAIL", "cce@albatross.invalid"),
                               ("DATE", "2000-01-01T00:00:00Z"))
        }
        return self.git(
            "commit-tree", tree, "-p", base.revision, "-m", "Albatross CCE snapshot", env=identity,
        ).decode("ascii").strip()

    @cached_property
    def audit_tree(self) -> str:
        subtree = f"{self.revision}:ansible/audit"
        try:
            if self.git("cat-file", "-t", subtree).strip() == b"tree":
                return self.git("rev-parse", subtree).decode("ascii").strip()
        except AuditUnavailable:
            pass
        return self.revision

    def audit_files(self) -> tuple[str, ...]:
        present = []
        for path in KISA_FILES:
            try:
                self.git("cat-file", "-e", f"{self.audit_tree}:{path}")
                present.append(path)
            except AuditUnavailable:
                continue
        if present and len(present) != len(KISA_FILES):
            raise AuditUnavailable("고정 커밋의 KISA 점검 파일 세트가 불완전합니다.")
        return PLAYBOOK_FILES + tuple(present)

    def unix_support_files(self) -> tuple[str, ...]:
        root = "files/checks/unix"
        listing = self.git("ls-tree", "-rz", self.audit_tree, "--", f"{root}/lib", f"{root}/cce_result.sh")
        files = []
        for entry in listing.split(b"\0"):
            metadata, _, path = entry.partition(b"\t")
            if metadata.startswith((b"100644 blob ", b"100755 blob ")) and re.fullmatch(
                rb"files/checks/unix/(?:cce_result\.sh|lib/[a-z]+\.sh)", path
            ):
                files.append(path.decode("ascii"))
        return tuple(files)

    def scan_checks(self) -> list[CceCheck] | None:
        required = (*PLAYBOOK_FILES, *KISA_FILES, *CCE_FILES)
        listing = self.git("ls-tree", "-rz", self.audit_tree, "--", *required, "files/checks")
        paths = set()
        for entry in listing.split(b"\0"):
            metadata, _, path = entry.partition(b"\t")
            if metadata.startswith((b"100644 blob ", b"100755 blob ")):
                paths.add(path)
        if CCE_FILES[0].encode() not in paths:
            return None
        if any(path.encode() not in paths for path in required):
            raise AuditUnavailable("고정 커밋에 필요한 CCE 플레이북 또는 분류 파일이 없습니다.")

        checks = []
        seen = set()
        try:
            for entry in self.controls():
                scope = entry["scope"]
                if scope not in SCRIPT_GROUPS or entry["method"] != "automatic":
                    continue
                code = entry["id"]
                directory, prefix = SCRIPT_GROUPS[scope]
                script = None
                if re.fullmatch(fr"{prefix}-[0-9]{{2}}", code):
                    expected = f"files/checks/{directory}/{code}.sh"
                    script = expected if expected.encode() in paths else None
                elif scope == "linux" and code == "linux.auditd.service":
                    expected = "files/checks/unix/auditd.sh"
                    script = expected if expected.encode() in paths else None
                else:
                    raise ValueError
                if script is None and entry.get("built_in") is not True:
                    continue
                if code in seen:
                    raise ValueError
                seen.add(code)
                checks.append(CceCheck(code=code, scope=scope, title=entry["title"], script=script))
        except (ValueError, TypeError, KeyError):
            raise AuditUnavailable("고정 커밋의 자동 점검 목록 형식을 확인하세요.") from None
        return checks

    def catalog_ready(self) -> bool:
        try:
            return bool(self.scan_checks())
        except AuditUnavailable:
            return False

    def web16_ready(self) -> bool:
        try:
            self.web16_files()
        except AuditUnavailable:
            return False
        return True

    def web16_files(self) -> tuple[str, ...]:
        files = self.audit_files()
        if not all(path in files for path in KISA_FILES) or (
            b"albatross_change_path" not in self.git("show", f"{self.audit_tree}:{WEB16_PLAYBOOK}")
            or b"--expected-plan" not in self.git("show", f"{self.audit_tree}:{WEB16_SCRIPT}")
        ):
            raise AuditUnavailable("고정 커밋에 WEB-16 계획 및 조치 파일이 필요합니다.")
        return (*files, WEB16_PLAYBOOK, WEB16_SCRIPT)

    def sync(self):
        try:
            self.git("cat-file", "-e", f"{self.revision}^{{commit}}")
        except AuditUnavailable:
            self.git("fetch", "--no-tags", "origin", self.revision, timeout=45)
        if self.scan_checks() is None:
            raise AuditUnavailable("Unix·Web·DB 점검 플레이북이 포함된 Git 커밋을 지정하세요.")


def vmware_nodes() -> dict[str, NodeSettings]:
    registry = os.getenv("MGMT_AUDIT_VMWARE_NODES")
    if not registry:
        return {}
    try:
        return TypeAdapter(dict[NodeId, NodeSettings]).validate_json(Path(registry).read_bytes())
    except (OSError, ValueError, TypeError):
        raise AuditUnavailable("VMware 노드 인벤토리 파일을 확인하세요.") from None


def automatic_audit_targets() -> dict:
    directory = os.getenv("MGMT_AUDIT_SSM_DIR", "")
    if not directory:
        return {}
    try:
        snapshot = json.loads((Path(directory) / "cce-targets.json").read_bytes())
        return snapshot["stacks"] if snapshot["version"] == 1 and isinstance(snapshot["stacks"], dict) else {}
    except (OSError, KeyError, TypeError, ValueError):
        return {}


def automatic_stack_entry(stack: StackConfig, publication: dict) -> dict | None:
    entry = publication.get(stack.stack_id)
    if not isinstance(entry, dict):
        return None
    try:
        lineage = str(stack.terraform_lineage) if stack.terraform_lineage else None
        vpc = entry["vpc_id"]
        if (not isinstance(vpc, str) or not VPC.fullmatch(vpc)
                or (entry["region"], entry["project"], entry["terraform_lineage"]) != (stack.region, stack.project, lineage)
                or not 0 <= time.time() - entry["observed_at"] <= 90):
            return None
        if "registered_vpc_id" in entry:
            if entry["registered_vpc_id"] != stack.vpc_id:
                return None
        elif stack.vpc_id not in (None, vpc):
            return None
        return entry
    except (KeyError, TypeError, ValueError):
        return None


def automatic_stack_nodes(stack: StackConfig, entry: dict | None, node_registry) -> dict[str, NodeSettings]:
    if entry is None or entry.get("conflict"):
        return {}
    try:
        vpc = entry["vpc_id"]
        nodes = node_registry.validate_python(entry["nodes"])
        directory = Path(os.environ["MGMT_AUDIT_SSM_DIR"])
        return {key: value for key, value in nodes.items() if value.ssm and not value.allow_auditd_repair
                and (value.ssm.region, value.ssm.vpc_id, value.ssm.node_id) == (stack.region, vpc, key)
                and (directory / value.ssm.socket_name).is_socket()}
    except (OSError, KeyError, TypeError, ValueError):
        return {}


def audit_nodes(stack: StackConfig | None) -> dict[str, NodeSettings]:
    node_registry = TypeAdapter(dict[NodeId, NodeSettings])
    registry = load_stack_registry()
    seen = set()
    publication = automatic_audit_targets()
    if registry is None:
        if stack is not None and not stack.legacy:
            raise AuditUnavailable("스택 등록이 변경되었습니다. 점검 대상을 다시 조회하세요.")
        location = os.getenv("MGMT_AUDIT_NODES")
        if not location:
            raise AuditUnavailable("점검 대상 인벤토리를 설정하세요.")
        nodes = node_registry.validate_json(Path(location).read_bytes())
    else:
        if stack is not None and not any((entry.stack_id, entry.project, entry.region) == (stack.stack_id, stack.project, stack.region)
                                         for entry in registry.stacks):
            raise AuditUnavailable("스택 등록이 변경되었습니다. 점검 대상을 다시 조회하세요.")
        nodes = {}
        for registered in registry.stacks:
            automatic = automatic_stack_entry(registered, publication)
            replaced_or_conflicted = automatic is not None and (
                automatic.get("conflict") or registered.vpc_id not in (None, automatic["vpc_id"])
            )
            current = {}
            try:
                if registered.audit_nodes_file and not replaced_or_conflicted:
                    current = node_registry.validate_json(registered.audit_nodes_file.read_bytes())
            except FileNotFoundError:
                pass
            if not current:
                current = automatic_stack_nodes(registered, automatic, node_registry)
            if seen.intersection(current):
                raise ValueError("Duplicate node identity in stack registry")
            seen.update(current)
            if stack is None or registered.stack_id == stack.stack_id:
                nodes.update(current)

    local_nodes = vmware_nodes()
    if (seen if registry else nodes.keys()) & local_nodes.keys():
        raise ValueError("Duplicate AWS and VMware node identity")
    if stack is None or (stack.includes_vmware and not (stack.vpc_id or stack.vpc_mode or stack.stack_id in publication)):
        nodes.update(local_nodes)
    return nodes


def load_settings(stack: StackConfig | None = None) -> AuditSettings:
    base_revision = audit_base_revision()
    required = {
        name: os.getenv(name)
        for name in ("MGMT_AUDIT_REPO", "MGMT_AUDIT_KNOWN_HOSTS")
    }
    if not base_revision or not all(required.values()):
        raise AuditUnavailable("점검 저장소, 고정 커밋, 대상 인벤토리와 SSH 호스트 키를 설정하세요.")
    try:
        revision = TypeAdapter(Revision).validate_python(base_revision)
        repo = Path(required["MGMT_AUDIT_REPO"]).resolve(strict=True)
        nodes = audit_nodes(stack)
        known_hosts = Path(required["MGMT_AUDIT_KNOWN_HOSTS"]).resolve(strict=True)
        private_key_value = os.getenv("MGMT_AUDIT_SSH_KEY")
        ssm_key_value = os.getenv("MGMT_AUDIT_SSM_SSH_KEY")
        ssm_key = Path(ssm_key_value).resolve() if ssm_key_value else None
        ssm_key = ssm_key if ssm_key and ssm_key.is_file() else None
        if private_key_value == DEFAULT_AUDIT_KEY and ssm_key and not Path(private_key_value).exists():
            private_key = None
        else:
            private_key = Path(private_key_value).resolve(strict=True) if private_key_value else None
        if not repo.is_dir() or not known_hosts.is_file() or (private_key is not None and not private_key.is_file()):
            raise ValueError
    except (OSError, ValueError, TypeError):
        raise AuditUnavailable("CCE 대상 인벤토리 또는 SSH 설정 파일을 확인하세요.") from None
    source = active_source(repo, revision)
    return AuditSettings(source.revision if source else revision, repo, nodes, known_hosts, private_key, source, ssm_key)


def write_inventory(path: Path, run: AuditRun, node: NodeSettings, settings: AuditSettings, variables: dict | None = None):
    known_hosts = settings.known_hosts
    private_key = settings.private_key
    proxy_options = []
    if node.ssm:
        private_key = private_key or settings.ssm_private_key
        directory = os.getenv("MGMT_AUDIT_SSM_DIR", "")
        relay = Path(directory) / node.ssm.socket_name
        if (not directory or not relay.is_socket() or node.ssm.node_id != run.node_id
                or private_key is None):
            raise AuditUnavailable("이 EC2의 CCE용 SSM 연결과 SSH 키를 확인하세요.")
        known_hosts = path.parent / "ssm-known-hosts"
        known_hosts.write_text(f"{run.node_id} {node.ssm.host_key}\n", encoding="utf-8")
        proxy = shlex.join([sys.executable, str(Path(__file__).with_name("audit_ssh_proxy.py")), str(relay)])
        proxy_options = ["-o", f"ProxyCommand={proxy}", "-o", "ConnectTimeout=25"]
    elif private_key is None and settings.ssm_private_key is not None:
        raise AuditUnavailable("수동 등록한 노드에 사용할 CCE SSH 키를 설정하세요.")
    ssh_args = [
        "-o", "StrictHostKeyChecking=yes",
        "-o", f"UserKnownHostsFile={known_hosts}",
        "-o", f"HostKeyAlias={run.node_id}",
        "-o", "BatchMode=yes",
        "-o", "PreferredAuthentications=publickey",
        "-o", "ForwardAgent=no",
        *proxy_options,
    ]
    if private_key:
        identity = path.parent / "identity"
        identity.write_bytes(private_key.read_bytes())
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
        **(variables or {}),
    }}}}
    path.write_text(json.dumps(payload), encoding="utf-8")


def cce_baseline() -> dict:
    """MGMT_CCE_BASELINE_FILE의 항목별 점검 기준값을 읽는다. 지정하지 않았거나 파일이 없으면 빈 기준값으로 점검한다."""
    location = os.environ.get(CCE_BASELINE_ENV)
    if not location:
        return {}
    try:
        data = json.loads(Path(location).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise AuditUnavailable(f"CCE 점검 기준값 파일({CCE_BASELINE_ENV})을 읽지 못했습니다.") from None
    if not isinstance(data, dict):
        raise AuditUnavailable(f"CCE 점검 기준값 파일({CCE_BASELINE_ENV})은 항목 코드별 JSON 객체여야 합니다.")
    return data


def build_cce_archive(root: Path, scripts: list[dict], unix_support: tuple[str, ...]) -> Path:
    files = {
        name: f"files/{name}"
        for name in ("audit_node.py", "cce_checks.py", "kisa_controls.py", "kisa_controls.json")
    }
    files.update({f"{script['code']}.sh": script["script"] for script in scripts})
    for source in FIX_SOURCES.values():
        if (root / source.index).is_file():
            files[Path(source.index).name] = source.index
    files.update({path.removeprefix("files/checks/unix/"): path for path in unix_support})
    destination = root / "cce-stage.tar.gz"
    with tarfile.open(destination, "w:gz") as archive:
        if any(name.startswith("lib/") for name in files):
            library = tarfile.TarInfo("lib")
            library.type = tarfile.DIRTYPE
            library.mode = 0o700
            archive.addfile(library)
        for name, relative in files.items():
            with (root / relative).open("rb") as source:
                member = tarfile.TarInfo(name)
                member.size = os.fstat(source.fileno()).st_size
                member.mode = 0o600
                archive.addfile(member, source)
    destination.chmod(0o600)
    return destination


def run_playbook(
    run: AuditRun, node: NodeSettings, settings: AuditSettings, playbook: str, timeout: int,
    *, expected_plan: str | None = None, on_progress: Callable[[AuditProgress], None] | None = None,
    unix_fix: dict | None = None, capture_fix_failure: bool = False,
) -> bytes:
    if os.name != "posix":
        raise AuditUnavailable("Ansible 점검 워커는 Linux MGMT에서 실행하세요.")
    if run.revision != settings.revision or not re.fullmatch(r"[0-9a-f]{40}", run.revision):
        raise AuditUnavailable("점검 커밋이 변경되었습니다. 현재 버전으로 다시 요청하세요.")

    with TemporaryDirectory(prefix="albatross-audit-") as directory:
        root = Path(directory)
        web16 = playbook == WEB16_PLAYBOOK and unix_fix is None
        if unix_fix is not None:
            files_to_archive = (*settings.web16_files(), FIX_HELPER,
                                FIX_SOURCES[fix_repository(unix_fix["kisa_control"])].pin, FIX_TASK)
        else:
            files_to_archive = settings.web16_files() if web16 else settings.audit_files()
        checks = None if web16 or unix_fix is not None else settings.scan_checks()
        scripts = [check.model_dump() for check in checks or [] if check.script]
        bundled = checks is not None and b"albatross_cce_archive" in settings.git(
            "show", f"{settings.audit_tree}:audit.yml"
        )
        if bundled and run.audit_scope != "auto":
            scripts = [script for script in scripts if script["scope"] == run.audit_scope]
        if checks is not None:
            unix_support = settings.unix_support_files() if any(script["scope"] == "linux" for script in scripts) else ()
            files_to_archive = (*files_to_archive, *CCE_FILES, *unix_support, *(script["script"] for script in scripts))
            for source in FIX_SOURCES.values():
                if settings.git("ls-tree", settings.audit_tree, "--", source.index).strip():
                    files_to_archive += (source.index,)
        archive = settings.git("archive", "--format=tar", settings.audit_tree, *files_to_archive)
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(root, filter="data")
        inventory = root / "inventory.yml"
        result_file = root / "report.json"
        progress_file = root / "progress.json"
        variables = None
        if unix_fix is not None:
            result_file = root / "cce-fix.json"
            variables = {**unix_fix, "albatross_change_path": str(result_file)}
        elif web16:
            result_file = root / "web16.json"
            variables = {"albatross_change_path": str(result_file), "kisa_control": "WEB-16"}
            if expected_plan is not None:
                variables.update(kisa_apply=True, kisa_expected_plan=expected_plan)
        elif checks is not None:
            variables = {"albatross_cce_codes": [check.code for check in checks],
                         "albatross_progress_path": str(progress_file),
                         "albatross_cce_baseline": cce_baseline()}
            if bundled:
                variables["albatross_cce_archive"] = str(build_cce_archive(root, scripts, unix_support))
            else:
                variables.update(albatross_cce_scripts=scripts, albatross_cce_unix_support=unix_support)
        write_inventory(inventory, run, node, settings, variables)
        control_directory = root / "ssh"
        control_directory.mkdir(mode=0o700)
        config = root / "ansible.cfg"
        config.write_text(
            "[defaults]\nhost_key_checking = True\ninterpreter_python = auto_silent\n"
            "[ssh_connection]\npipelining = True\n"
            "ssh_args = -o ControlMaster=auto -o ControlPersist=120s\n"
            f"control_path_dir = {control_directory}\n",
            encoding="utf-8",
        )
        env = {
            key: value for key, value in os.environ.items()
            if not key.startswith("ANSIBLE_") and key != "MGMT_DB_DSN"
        }
        env["ANSIBLE_CONFIG"] = str(config)
        try:
            with subprocess.Popen(
                ["ansible-playbook", "-i", str(inventory), str(root / playbook)],
                cwd=root, env=env, start_new_session=True, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            ) as proc:
                try:
                    status = wait_for_playbook(proc, timeout, progress_file, on_progress if checks is not None else None)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    raise AuditUnavailable("Ansible 작업 시간이 초과되었습니다. 대상 상태를 확인하세요.") from None
            if status:
                if unix_fix is not None and result_file.is_file():
                    if capture_fix_failure:
                        return result_file.read_bytes()
                    result = json.loads(result_file.read_bytes())
                    message = result.get("message") or result["reason_code"]
                    raise AuditUnavailable(f"CCE 조치 {result['outcome']}: {message}"[:1024])
                raise AuditUnavailable("Ansible 작업에 실패했습니다. SSH 호스트 키, 연결과 sudo 권한을 확인하세요.")
            return result_file.read_bytes()
        except (OSError, ValueError):
            raise AuditUnavailable("점검 워커 실행 환경 또는 결과 파일을 확인하세요.") from None


def wait_for_playbook(proc, timeout, progress_file, on_progress):
    if on_progress is None:
        return proc.wait(timeout=timeout)
    deadline = time.monotonic() + timeout
    previous = None
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired("ansible-playbook", timeout)
        try:
            status = proc.wait(timeout=min(remaining, 0.45))
        except subprocess.TimeoutExpired:
            status = None
        try:
            progress = AuditProgress.model_validate_json(progress_file.read_bytes())
        except (OSError, ValueError):
            progress = None
        if progress is not None and progress != previous:
            on_progress(progress)
            previous = progress
        if status is not None:
            return status


def collect_report(
    run: AuditRun, node: NodeSettings, settings: AuditSettings, *, on_progress: Callable[[AuditProgress], None] | None = None,
) -> Observation:
    auditd = run.kind == "repair" and run.web16_plan_id is None
    if auditd:
        try:
            index = json.loads(settings.git("show", f"{settings.audit_tree}:{FIX_INDEX}"))
            if index["revision"] != settings.fix_pin() or "linux.auditd.service" not in index["controls"]:
                raise ValueError
        except (ValueError, KeyError, TypeError, AuditUnavailable):
            raise AuditUnavailable("승인된 CCE-UNIX 스냅샷을 동기화한 뒤 auditd를 조치하세요.") from None
        run_playbook(run, node, settings, WEB16_PLAYBOOK, 420, unix_fix={
            "kisa_control": "linux.auditd.service", "kisa_apply": True,
            "kisa_cce_sha": index["revision"], "kisa_cce_repository": str(settings.repo),
        })
    playbook = "recheck.yml" if auditd else "audit.yml"
    evidence = run_playbook(run, node, settings, playbook, 240, on_progress=on_progress)
    try:
        report = Observation.model_validate_json(evidence)
    except ValueError:
        raise AuditUnavailable("점검 워커 실행 환경 또는 결과 파일을 확인하세요.") from None
    if report.audit_scope != run.audit_scope:
        raise AuditUnavailable("고정된 점검 스크립트가 선택한 점검 범위의 결과를 반환하지 않았습니다.")
    return report.model_copy(update={"address": node.address})


def collect_web16_change(
    run: AuditRun, node: NodeSettings, settings: AuditSettings, *, expected_plan: str | None = None,
) -> Web16Change:
    evidence = run_playbook(run, node, settings, WEB16_PLAYBOOK, 180, expected_plan=expected_plan)
    try:
        data = json.loads(evidence)
        if isinstance(data, dict) and data.get("control") == "WEB-16" and isinstance(data.get("error"), str):
            raise AuditUnavailable(data["error"][:1024])
        change = Web16Change.model_validate(data)
    except ValueError:
        raise AuditUnavailable("WEB-16 조치 스크립트의 결과 형식을 확인하세요.") from None
    if expected_plan is None and not change.changed:
        return change
    if expected_plan == change.plan_hash and change.changed and change.after and change.after.status == "pass":
        return change
    raise AuditUnavailable("WEB-16 변경과 서비스 검증 결과를 확인하지 못했습니다.")


def missing_baseline(code: str) -> str | None:
    """조치에 필요한 CCE-DBMS 기준값이 없으면 이유를 돌려준다. UNIX 항목에는 적용하지 않는다."""
    if code not in REQUIRED_BASELINE:
        return None
    entry = cce_baseline().get(code)
    missing = [key for key in REQUIRED_BASELINE[code] if not (isinstance(entry, dict) and entry.get(key))]
    return f"{code} 조치에 필요한 기준값({', '.join(missing)})이 없습니다. CCE 점검 기준값 파일을 확인하세요." if missing else None


def unix_fix_description(settings: AuditSettings, code: str) -> tuple[str, FixDescription]:
    repo_id = fix_repository(code)
    try:
        index = json.loads(settings.git("show", f"{settings.audit_tree}:{FIX_SOURCES[repo_id].index}"))
        revision = index["revision"]
        if revision != settings.fix_pin(repo_id):
            raise ValueError
        return revision, FixDescription.model_validate(index["controls"][code])
    except (AuditUnavailable, KeyError, TypeError, ValueError):
        raise AuditUnavailable(f"승인된 {REPOSITORIES[repo_id].name} 조치 스냅샷을 동기화하세요.") from None


def collect_unix_fix(run, node, settings, code, operation, *, consent=False, backup_id=None, consent_flag=None):
    """CCE-UNIX 또는 CCE-DBMS 조치를 실행한다. consent_flag는 미리보기 계획이 요구한 조건부 동의 옵션이다."""
    revision, description = unix_fix_description(settings, code)
    if description.mode != "auto":
        raise AuditUnavailable("이 항목은 운영자가 직접 검토해야 합니다.")
    variables = {"kisa_control": code, "kisa_cce_sha": revision, "kisa_cce_repository": str(settings.repo)}
    if code == "U-38" and operation != "rollback" and any(i.name == "allow-services" for i in description.inputs):
        entry = cce_baseline().get(code, {})
        args = entry.get("args", []) if isinstance(entry, dict) else []
        if args != []:
            if not (isinstance(args, list) and len(args) == 2 and args[0] == "--allow-services"
                    and isinstance(args[1], str) and re.fullmatch(r"[A-Za-z0-9@._-]+(,[A-Za-z0-9@._-]+)*", args[1])):
                raise AuditUnavailable("U-38 허용 서비스 목록을 확인하세요.")
            variables["kisa_inputs"] = {"allow-services": args[1]}
    if is_dbms(code):
        if operation != "rollback" and (reason := missing_baseline(code)):
            raise AuditUnavailable(reason)
        entry = cce_baseline().get(code)
        if isinstance(entry, dict):
            variables["kisa_baseline"] = {code: entry}
    if operation == "apply":
        flag = description.consent_flag or (consent_flag if is_dbms(code) else None)
        if (description.requires_consent or flag) and not consent:
            raise AuditUnavailable("조치 영향에 대한 명시적 동의가 필요합니다.")
        variables["kisa_apply"] = True
        if flag and consent:
            variables["kisa_" + flag[2:].replace("-", "_")] = True
    elif operation == "rollback":
        variables.update(kisa_rollback=True, kisa_backup_id=backup_id)
    evidence = run_playbook(run, node, settings, WEB16_PLAYBOOK, 420, unix_fix=variables, capture_fix_failure=True)
    try:
        return FixResult.model_validate_json(evidence)
    except ValueError:
        raise AuditUnavailable("CCE 조치 결과를 읽지 못했습니다.") from None
