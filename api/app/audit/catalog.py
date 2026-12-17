"""CCE 저장소의 고정 커밋과 스크립트 목록을 검증한다."""

import json
import re
import subprocess
import sys
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path
from tempfile import TemporaryDirectory
from ..audit_models import CceCheck, NodeSettings, is_dbms
from ..audit_source import (
    AuditUnavailable,
    BranchSource,
    CceRepository,
    REPOSITORIES,
    RepositoryId,
    RepositorySelection,
    audit_git,
)


PLAYBOOK_FILES = ("audit.yml", "recheck.yml", "files/audit_node.py")
CONTROL_CATALOG = "files/kisa_controls.json"
FIX_INDEX = "files/cce_unix_fixes.json"
FIX_PIN = "files/cce_unix_revision.txt"
WEB_FIX_INDEX = "files/cce_web_fixes.json"
WEB_FIX_PIN = "files/cce_web_revision.txt"
DBMS_FIX_INDEX = "files/cce_dbms_fixes.json"
DBMS_FIX_PIN = "files/cce_dbms_revision.txt"
FIX_HELPER = "files/cce_fix_snapshot.py"
FIX_TASK = "tasks/cce-fix.yml"
KISA_FILES = ("tasks/kisa-stage.yml", "files/kisa_controls.py", CONTROL_CATALOG)
CCE_FILES = ("files/cce_checks.py", "tasks/cce-progress.yml")
SCRIPT_GROUPS = {repository.scope: (repository.directory, repository.prefix) for repository in REPOSITORIES.values()}
FIX_PLAYBOOK = "remediate-kisa.yml"
DEFAULT_AUDIT_KEY = "/run/audit-auth/node_key"
CCE_BASELINE_ENV = "MGMT_CCE_BASELINE_FILE"
# 값이 없으면 조치할 수 없는 CCE-DBMS 기준값.
REQUIRED_BASELINE = {"D-02": ("allowed_roles",), "D-03": ("expiry_roles", "max_password_days"), "D-26": ("required_settings",)}


@dataclass(frozen=True)
class FixSource:
    pin: str
    index: str
    directory: str


FixIndexCache = dict[tuple[RepositoryId, str], dict]

FIX_SOURCES: dict[RepositoryId, FixSource] = {
    "unix": FixSource(FIX_PIN, FIX_INDEX, "cce-unix"),
    "web": FixSource(WEB_FIX_PIN, WEB_FIX_INDEX, "cce-web"),
    "dbms": FixSource(DBMS_FIX_PIN, DBMS_FIX_INDEX, "cce-dbms"),
}


def fix_repository(code: str) -> RepositoryId:
    if code.startswith("WEB-"):
        return "web"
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
                     *([f"--{repo_id}"] if repo_id != "unix" else [])],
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

    def assemble_checks(self, selections: dict[RepositoryId, RepositorySelection], *,
                        fix_indexes: FixIndexCache | None = None) -> str:
        if fix_indexes is None:
            fix_indexes = {}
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
                key = (repo_id, selection.revision)
                if key not in fix_indexes:
                    fix_indexes[key] = base.fix_index(selection.revision, repo_id)
                fixes = fix_indexes[key]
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

    def sync(self):
        try:
            self.git("cat-file", "-e", f"{self.revision}^{{commit}}")
        except AuditUnavailable:
            self.git("fetch", "--no-tags", "origin", self.revision, timeout=45)
        if self.scan_checks() is None:
            raise AuditUnavailable("Unix·Web·DB 점검 플레이북이 포함된 Git 커밋을 지정하세요.")
