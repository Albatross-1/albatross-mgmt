"""CCE 저장소의 고정 커밋과 스크립트 목록을 검증한다."""  # 점검 목록 모듈의 책임을 문서화한다

import json  # 점검 목록에 필요한 json 모듈을 불러온다
import os
import re  # 점검 목록에 필요한 re 모듈을 불러온다
import subprocess  # 점검 목록에 필요한 subprocess 모듈을 불러온다
import sys  # 점검 목록에 필요한 sys 모듈을 불러온다
from dataclasses import dataclass, replace  # dataclasses에서 dataclass, replace를 가져온다
from functools import cached_property  # functools에서 cached_property를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from tempfile import TemporaryDirectory  # tempfile에서 TemporaryDirectory를 가져온다
from ..audit_models import CceCheck, NodeSettings, is_dbms  # audit_models에서 CceCheck 등 3개 이름을 가져온다
from ..audit_source import (  # audit_source 모듈에서 점검 목록에 필요한 이름을 가져온다
    AuditUnavailable,  # AuditUnavailable를 관련 항목에 포함한다
    BranchSource,  # 브랜치 원본을 관련 항목에 포함한다
    CceRepository,  # CCE 저장소를 관련 항목에 포함한다
    REPOSITORIES,  # REPOSITORIES을 관련 항목에 포함한다
    RepositoryId,  # 저장소 ID를 관련 항목에 포함한다
    RepositorySelection,  # 저장소 선택 정보를 관련 항목에 포함한다
    audit_git,  # 점검 Git을 관련 항목에 포함한다
)  # 점검 목록의 인수 구성을 마친다


PLAYBOOK_FILES = ("audit.yml", "recheck.yml", "files/audit_node.py")  # 점검 목록의 PLAYBOOK_FILES을 정한다
CONTROL_CATALOG = "files/kisa_controls.json"  # 점검 목록의 CONTROL_CATALOG을 정한다
SOURCE_MANIFEST = "files/cce_sources.json"
FIX_INDEX = "files/cce_unix_fixes.json"  # 점검 목록의 조치 순번을 정한다
FIX_PIN = "files/cce_unix_revision.txt"  # 점검 목록의 FIX_PIN을 정한다
WEB_FIX_INDEX = "files/cce_web_fixes.json"  # 점검 목록의 Web 조치 순번을 정한다
WEB_FIX_PIN = "files/cce_web_revision.txt"  # 점검 목록의 WEB_FIX_PIN을 정한다
DBMS_FIX_INDEX = "files/cce_dbms_fixes.json"  # 점검 목록의 DBMS 조치 순번을 정한다
DBMS_FIX_PIN = "files/cce_dbms_revision.txt"  # 점검 목록의 DBMS_FIX_PIN을 정한다
FIX_HELPER = "files/cce_fix_snapshot.py"  # 점검 목록의 FIX_HELPER을 정한다
FIX_TASK = "tasks/cce-fix.yml"  # 점검 목록의 조치 작업을 정한다
KISA_FILES = ("tasks/kisa-stage.yml", "files/kisa_controls.py", CONTROL_CATALOG)  # 점검 목록의 KISA_FILES을 정한다
CCE_FILES = ("files/cce_checks.py", "tasks/cce-progress.yml")  # 점검 목록의 CCE 파일 목록을 정한다
SCRIPT_GROUPS = {repository.scope: (repository.directory, repository.prefix) for repository in REPOSITORIES.values()}  # 스크립트 그룹 목록 값을 결정할 조건을 비교한다
FIX_PLAYBOOK = "remediate-kisa.yml"  # 점검 목록의 FIX_PLAYBOOK을 정한다
DEFAULT_AUDIT_KEY = "/run/audit-auth/node_key"  # 기본 점검 키를 현재 값에 맞춰 구성한다
CCE_BASELINE_ENV = "MGMT_CCE_BASELINE_FILE"  # 점검 목록의 CCE 기준값 환경변수를 정한다
# 값이 없으면 조치할 수 없는 CCE-DBMS 기준값.
REQUIRED_BASELINE = {"D-02": ("allowed_roles",), "D-03": ("expiry_roles", "max_password_days"), "D-26": ("required_settings",)}  # 점검 목록의 REQUIRED_BASELINE를 정한다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class FixSource:  # 점검 목록 관련 데이터와 동작을 FixSource 클래스에 모은다
    pin: str  # pin 필드의 자료형을 지정한다
    index: str  # 순번 필드의 자료형을 지정한다
    directory: str  # 디렉터리 필드의 자료형을 지정한다


FixIndexCache = dict[tuple[RepositoryId, str], dict]  # 점검 목록의 조치 순번 캐시를 정한다

FIX_SOURCES: dict[RepositoryId, FixSource] = {  # 점검 목록의 FIX_SOURCES을 정한다
    "unix": FixSource(FIX_PIN, FIX_INDEX, "cce-unix"),  # Unix 항목에 대응하는 값을 지정한다
    "web": FixSource(WEB_FIX_PIN, WEB_FIX_INDEX, "cce-web"),  # Web 항목에 대응하는 값을 지정한다
    "dbms": FixSource(DBMS_FIX_PIN, DBMS_FIX_INDEX, "cce-dbms"),  # DBMS 항목에 대응하는 값을 지정한다
}  # 점검 목록의 처리 범위를 닫는다


def fix_repository(code: str) -> RepositoryId:  # 점검 목록의 fix_repository 결과를 RepositoryId 형식으로 반환한다
    if code.startswith("WEB-"):  # code.startswith 조건에 따라 점검 목록 처리를 나눈다
        return "web"  # 점검 목록 처리 결과를 호출부에 반환한다
    return "dbms" if is_dbms(code) else "unix"  # 점검 목록 처리 결과를 호출부에 반환한다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class AuditSettings:  # 점검 목록 관련 데이터와 동작을 AuditSettings 클래스에 모은다
    revision: str  # 리비전 필드의 자료형을 지정한다
    repo: Path  # 저장소 필드의 자료형을 지정한다
    nodes: dict[str, NodeSettings]  # 노드 목록 필드의 자료형을 지정한다
    known_hosts: Path  # known_hosts 필드의 자료형을 지정한다
    private_key: Path | None  # 사설 키 필드의 자료형을 지정한다
    source: BranchSource | None = None  # 원본 값이 아직 없음을 나타낸다
    ssm_private_key: Path | None = None  # SSM 사설 키 값이 아직 없음을 나타낸다

    @property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def base_revision(self) -> str:  # base_revision을 호출 시점의 속성값으로 계산한다
        return self.source.base_revision if self.source else self.revision  # 점검 목록 처리 결과를 호출부에 반환한다

    def git(self, *args, timeout: int = 10, data: bytes | None = None, env: dict | None = None) -> bytes:  # 점검 목록의 git 결과를 bytes 형식으로 반환한다
        return audit_git(self.repo, *args, timeout=timeout, data=data, env=env)  # audit_git 호출 결과를 반환한다

    def for_revision(self, revision: str) -> "AuditSettings":
        """대상과 권한은 현재 등록에서, 실행 코드는 서버가 보관한 점검 버전에서 읽는다."""
        if not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise AuditUnavailable("점검 커밋 형식을 확인하세요.")
        if revision in (self.revision, self.base_revision):
            self.git("cat-file", "-e", f"{revision}^{{commit}}")
            return self if revision == self.revision else replace(self, revision=revision, source=None)

        # 외부 저장소 원본이나 임의 Git 객체를 관리용 플레이북으로 실행하지 않는다.
        for group in ("audit-revisions", "audit-releases"):
            ref = f"refs/albatross/{group}/{revision}"
            try:
                retained = self.git("rev-parse", "--verify", f"{ref}^{{commit}}").strip()
            except AuditUnavailable:
                continue
            if retained == revision.encode("ascii"):
                return replace(self, revision=revision, source=None)
        raise AuditUnavailable("점검 당시 버전을 찾을 수 없습니다. 새 점검을 실행하세요.")

    def repository_revisions(self) -> dict[RepositoryId, str]:
        """보고서에 남길 원본 커밋은 현재 브랜치와 무관하게 실행 트리에서 읽는다."""
        if not self.git("ls-tree", self.audit_tree, "--", SOURCE_MANIFEST).strip():
            return {}  # 저장소별 버전을 기록하지 않던 기존 보고서
        try:
            data = json.loads(self.git("show", f"{self.audit_tree}:{SOURCE_MANIFEST}"))
            if not isinstance(data, dict) or data.keys() - REPOSITORIES.keys():
                raise ValueError
            return {key: RepositorySelection.model_validate(value).revision for key, value in data.items()}
        except ValueError:
            raise AuditUnavailable("점검 스크립트의 저장소별 커밋을 확인할 수 없습니다.") from None

    def controls(self) -> list[dict]:  # 점검 목록의 controls 결과를 list[dict] 형식으로 반환한다
        try:  # 점검 목록 작업 중 발생할 예외를 이 범위에서 처리한다
            controls = json.loads(self.git("show", f"{self.audit_tree}:{CONTROL_CATALOG}"))  # JSON을 해석해 controls을 얻는다
            if not isinstance(controls, list) or any(  # 점검 목록에서 예상한 자료형과 다른지 확인한다
                not isinstance(control, dict) or not all(isinstance(control.get(key), str) for key in ("id", "scope", "method"))  # 점검 목록의 각 항목을 조건에 맞춰 변환한다
                for control in controls  # 점검 목록에서 control을 하나씩 처리한다
            ):  # controls의 인수 구성을 마친다
                raise ValueError  # 점검 목록에서 ValueError을 호출부에 전달한다
        except ValueError:  # 점검 목록에서 ValueError을 받아 처리한다
            raise AuditUnavailable("고정 커밋의 자동 점검 목록 형식을 확인하세요.") from None  # 점검 목록의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        return controls  # controls을 호출부에 반환한다

    def fix_approval(self, repo_id: RepositoryId = "unix") -> RepositorySelection | None:  # 점검 목록의 fix_approval 결과를 RepositorySelection | None 형식으로 반환한다
        if repo_id not in FIX_SOURCES:  # 저장소 ID 조건이 성립하지 않는 경우를 처리한다
            return None  # 점검 목록 결과가 없음을 반환한다
        name = REPOSITORIES[repo_id].name  # 점검 목록의 이름을 정한다
        try:  # 점검 목록 작업 중 발생할 예외를 이 범위에서 처리한다
            contents = self.git("show", f"{self.audit_tree}:{FIX_SOURCES[repo_id].pin}").decode("ascii").splitlines()  # git 호출 결과를 contents 값으로 사용한다
        except AuditUnavailable:  # 점검 목록에서 AuditUnavailable를 받아 처리한다
            return None  # 점검 목록 결과가 없음을 반환한다
        except UnicodeError:  # 점검 목록에서 UnicodeError을 받아 처리한다
            raise AuditUnavailable(f"{name} 조치 고정 SHA를 확인하세요.") from None  # 점검 목록의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        if len(contents) != 2 or not re.fullmatch(r"[0-9a-f]{40}", contents[0]):  # 점검 목록에서 항목 수가 허용 범위에 있는지 확인한다
            raise AuditUnavailable(f"{name} 조치 고정 SHA와 브랜치를 확인하세요.")  # 점검 목록에서 AuditUnavailable를 호출부에 전달한다
        self.git("check-ref-format", f"refs/heads/{contents[1]}")  # 점검 목록에서 git을 호출한다
        return RepositorySelection(revision=contents[0], branch=contents[1])  # RepositorySelection 호출 결과를 반환한다

    def fix_pin(self, repo_id: RepositoryId = "unix") -> str | None:  # 점검 목록의 fix_pin 결과를 str | None 형식으로 반환한다
        approval = self.fix_approval(repo_id)  # fix_approval 호출 결과를 approval 값으로 사용한다
        return approval.revision if approval else None  # 점검 목록 처리 결과를 호출부에 반환한다

    def fix_index(self, sha: str, repo_id: RepositoryId = "unix") -> dict:  # 점검 목록의 fix_index 결과를 dict 형식으로 반환한다
        with TemporaryDirectory(prefix="albatross-cce-fix-index-") as directory:  # 점검 목록 처리 후 자원을 정리할 수 있게 범위를 정한다
            root = Path(directory)  # Path 호출 결과를 루트 값으로 사용한다
            (root / Path(FIX_HELPER).name).write_bytes(self.git("show", f"{self.audit_tree}:{FIX_HELPER}"))  # 루트를 fix_index 처리에 사용한다
            (root / Path(FIX_SOURCES[repo_id].pin).name).write_text(sha, encoding="ascii")  # 루트를 fix_index 처리에 사용한다
            try:  # 점검 목록 작업 중 발생할 예외를 이 범위에서 처리한다
                result = subprocess.run(  # run 호출 결과를 결과 값으로 사용한다
                    [sys.executable, str(root / Path(FIX_HELPER).name), "index", sha, str(self.repo),  # sys을 fix_index 처리에 사용한다
                     *([f"--{repo_id}"] if repo_id != "unix" else [])],  # 점검 목록 값과 기대값을 비교한다
                    # 조치 설명을 읽는 하위 프로세스에는 API의 인증 환경변수를 전달하지 않는다.
                    env={"PATH": "/usr/local/bin:" + os.defpath, "HOME": str(root), "LANG": "C.UTF-8",
                         "GIT_CONFIG_NOSYSTEM": "1", "PYTHONDONTWRITEBYTECODE": "1"},
                    cwd=root,
                    capture_output=True, stdin=subprocess.DEVNULL, timeout=90, check=True,  # 점검 목록의 capture_output을 정한다
                )  # fix_index의 인수 구성을 마친다
                return json.loads(result.stdout)  # loads 호출 결과를 반환한다
            except (OSError, ValueError, subprocess.SubprocessError):  # 점검 목록에서 OSError, ValueError, SubprocessError을 받아 처리한다
                raise AuditUnavailable(f"승인한 {REPOSITORIES[repo_id].name} 조치 계약을 읽지 못했습니다.") from None  # 점검 목록의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다

    def retained_fix_index(self, repo_id: RepositoryId, selection: RepositorySelection) -> dict | None:
        """다른 저장소만 바뀌었으면 같은 실행본에서 검증한 조치 설명을 재사용한다."""
        if not self.source or self.source.selections.get(repo_id) != selection:
            return None
        source = FIX_SOURCES[repo_id]
        prefix = f"files/{source.directory}/"
        try:
            index = json.loads(self.git("show", f"{self.audit_tree}:{source.index}"))
            if index["revision"] != selection.revision or self.fix_pin(repo_id) != selection.revision:
                return None
            paths = self.git("ls-tree", "--name-only", "-rz", self.audit_tree, "--", prefix + "fix/")
            index["fix_files"] = [path.removeprefix(prefix) for path in paths.decode("ascii").split("\0") if path]
            return index
        except (AuditUnavailable, KeyError, TypeError, ValueError):
            return None

    def repository_index_entries(self, repository: CceRepository, revision: str, approved: set[bytes]) -> list[bytes]:  # 점검 목록의 repository_index_entries 결과를 list[bytes] 형식으로 반환한다
        listing = self.git("ls-tree", "-rz", revision, "--", "check/")  # git 호출 결과를 listing 값으로 사용한다
        scope_dir = f"files/checks/{repository.directory}/".encode("ascii")  # scope_dir을 현재 값에 맞춰 구성한다
        check_name = re.compile(rb"%s-[0-9]{2}\.sh%s" % (  # 검사 이름 검사에 쓸 정규식을 미리 컴파일한다
            repository.prefix.encode("ascii"), rb"|auditd\.sh" if repository.scope == "linux" else b""  # 점검 목록에서 encode를 호출한다
        ))  # repository_index_entries의 인수 구성을 마친다
        helper_name = re.compile(rb"(?:cce_result\.sh|lib/[a-z]+\.sh)")  # helper_name 검사에 쓸 정규식을 미리 컴파일한다
        entries = []  # entries 항목을 모을 빈 공간을 준비한다
        helpers = []  # helpers 항목을 모을 빈 공간을 준비한다
        for entry in filter(None, listing.split(b"\0")):  # 점검 목록에서 항목을 하나씩 처리한다
            metadata, _, path = entry.partition(b"\t")  # 메타데이터, _, 경로를 결과에서 나누어 받는다
            mode, kind, blob = metadata.split()  # 실행 모드, 유형, blob를 결과에서 나누어 받는다
            if kind != b"blob" or mode not in (b"100644", b"100755") or not path.startswith(b"check/"):  # 유형 값이 비교 기준과 일치하는지 확인한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            relative = path.removeprefix(b"check/")  # removeprefix 호출 결과를 relative 값으로 사용한다
            record = mode + b" " + blob + b"\t" + scope_dir + relative + b"\0"  # 점검 목록의 기록을 정한다
            if relative in approved and check_name.fullmatch(relative):  # relative 조건에 따라 점검 목록 처리를 나눈다
                entries.append(record)  # entries에 항목을 추가한다
            elif repository.scope == "linux" and helper_name.fullmatch(relative):  # repository.scope 값이 비교 기준과 일치하는지 확인한다
                helpers.append(record)  # helpers에 항목을 추가한다
        return entries + helpers if entries else []  # 점검 목록 처리 결과를 호출부에 반환한다

    def assemble_checks(self, selections: dict[RepositoryId, RepositorySelection], *,  # selections, 저장소 선택 정보를 받아 점검 목록의 assemble_checks 작업을 처리한다
                        fix_indexes: FixIndexCache | None = None) -> str:  # fix_indexes 값을 결정할 조건을 비교한다
        if fix_indexes is None:  # fix_indexes 값이 있는지 확인한다
            fix_indexes = {}  # fix_indexes 항목을 모을 빈 공간을 준비한다
        base = replace(self, revision=self.base_revision, source=None)  # replace 호출 결과를 base 값으로 사용한다
        base_tree = self.git("rev-parse", "--verify", f"{base.audit_tree}^{{tree}}").decode("ascii").strip()  # git 호출 결과를 base_tree 값으로 사용한다
        controls = base.controls()  # controls 호출 결과를 controls 값으로 사용한다
        changes = []  # 변경 목록 항목을 모을 빈 공간을 준비한다

        def add_file(path: str, content: bytes):
            blob = self.git("hash-object", "-w", "--stdin", data=content).strip()
            changes.append(b"100644 " + blob + b"\t" + path.encode() + b"\0")

        # 스크립트 내용이 같아도 원본 커밋이 다르면 별도 실행 버전으로 보존한다.
        manifest = {key: value.model_dump() for key, value in selections.items()}
        add_file(SOURCE_MANIFEST, json.dumps(manifest, sort_keys=True).encode())
        external_scopes = set()
        for repo_id, selection in selections.items():  # 점검 목록에서 repo_id, selection을 하나씩 처리한다
            repository = REPOSITORIES[repo_id]  # 지정한 위치에서 저장소를 읽는다
            listing = self.git("ls-tree", "-rz", base_tree, "--", f"files/checks/{repository.directory}/")  # git 호출 결과를 listing 값으로 사용한다
            for entry in filter(None, listing.split(b"\0")):  # 점검 목록에서 항목을 하나씩 처리한다
                path = entry.partition(b"\t")[2]  # partition 호출 결과를 경로 값으로 사용한다
                changes.append(b"0 " + b"0" * 40 + b"\t" + path + b"\0")  # 변경 목록에 항목을 추가한다
            approved = {  # 점검 목록의 approved를 정한다
                f"{control['id']}.sh".encode()  # control을 assemble_checks 처리에 사용한다
                for control in controls if control["scope"] == repository.scope and control["method"] == "automatic"  # 점검 목록에서 control을 하나씩 처리한다
            }  # assemble_checks의 처리 범위를 닫는다
            # main만 조치 계약을 검사한다. 임의 브랜치에서는 점검만 허용한다.
            if selection.branch == "main" and base.fix_approval(repo_id) is not None:
                source = FIX_SOURCES[repo_id]
                add_file(source.pin, f"{selection.revision}\nmain\n".encode("ascii"))
                key = (repo_id, selection.revision)  # 점검 목록의 키를 정한다
                if key not in fix_indexes:  # 키 조건이 성립하지 않는 경우를 처리한다
                    fix_indexes[key] = self.retained_fix_index(repo_id, selection) or base.fix_index(
                        selection.revision, repo_id,
                    )  # fix_indexes에 키별 값을 기록한다
                fixes = fix_indexes[key]  # 지정한 위치에서 fixes을 읽는다
                if "linux.auditd.service" in fixes["controls"]:  # linux.auditd.service 조건에 따라 점검 목록 처리를 나눈다
                    approved.add(b"auditd.sh")  # approved에 항목을 추가한다
                listing = self.git("ls-tree", "-rz", selection.revision, "--", "fix/")  # git 호출 결과를 listing 값으로 사용한다
                approved_fixes = {path.encode("ascii") for path in fixes["fix_files"]}  # approved_fixes 값을 결정할 조건을 비교한다
                for entry in filter(None, listing.split(b"\0")):  # 점검 목록에서 항목을 하나씩 처리한다
                    metadata, _, path = entry.partition(b"\t")  # 메타데이터, _, 경로를 결과에서 나누어 받는다
                    mode, kind, blob = metadata.split()  # 실행 모드, 유형, blob를 결과에서 나누어 받는다
                    if path in approved_fixes and kind == b"blob" and mode in (b"100644", b"100755"):  # 경로 값이 비교 기준과 일치하는지 확인한다
                        changes.append(mode + b" " + blob + f"\tfiles/{source.directory}/".encode() + path + b"\0")  # 변경 목록에 항목을 추가한다
                content = json.dumps({"revision": fixes["revision"], "controls": fixes["controls"]},  # 내용을 JSON 문자열로 직렬화한다
                                     ensure_ascii=False).encode()  # 점검 목록의 ensure_ascii를 정한다
                add_file(source.index, content)
            external_scopes.add(repository.scope)
            changes.extend(self.repository_index_entries(repository, selection.revision, approved))

        # main에서 제거한 항목은 관리 앱의 예전 내장 점검으로 대체하지 않는다.
        disabled_defaults = [
            control for control in controls if control["scope"] in external_scopes and control.get("built_in") is True
        ]
        if disabled_defaults:
            for control in disabled_defaults:
                control["built_in"] = False
            add_file(CONTROL_CATALOG, json.dumps(controls, ensure_ascii=False).encode())
        with TemporaryDirectory(prefix="albatross-audit-index-") as directory:  # 점검 목록 처리 후 자원을 정리할 수 있게 범위를 정한다
            env = {"GIT_INDEX_FILE": str(Path(directory) / "index")}  # 점검 목록의 환경변수를 정한다
            self.git("read-tree", base_tree, env=env)  # 점검 목록에서 git을 호출한다
            self.git("update-index", "-z", "--index-info", data=b"".join(changes), env=env)  # 점검 목록에서 git을 호출한다
            tree = self.git("write-tree", env=env).decode("ascii").strip()  # git 호출 결과를 tree 값으로 사용한다
        if tree == base_tree:  # tree 값이 비교 기준과 일치하는지 확인한다
            return base.revision  # base.revision을 호출부에 반환한다
        identity = {  # 점검 목록의 식별 정보를 정한다
            f"GIT_{role}_{key}": value  # Git을 assemble_checks 처리에 사용한다
            for role in ("AUTHOR", "COMMITTER")  # 점검 목록에서 역할을 하나씩 처리한다
            for key, value in (("NAME", "Albatross CCE"), ("EMAIL", "cce@albatross.invalid"),  # 점검 목록에서 key, value를 하나씩 처리한다
                               ("DATE", "2000-01-01T00:00:00Z"))  # 날짜를 assemble_checks 처리에 사용한다
        }  # assemble_checks의 처리 범위를 닫는다
        return self.git(  # git 호출 결과를 반환한다
            "commit-tree", tree, "-p", base.revision, "-m", "Albatross CCE snapshot", env=identity,  # 커밋을 assemble_checks 처리에 사용한다
        ).decode("ascii").strip()  # decode를 assemble_checks 처리에 사용한다

    @cached_property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def audit_tree(self) -> str:  # 점검 목록의 audit_tree 결과를 str 형식으로 반환한다
        subtree = f"{self.revision}:ansible/audit"  # subtree를 현재 값에 맞춰 구성한다
        try:  # 점검 목록 작업 중 발생할 예외를 이 범위에서 처리한다
            if self.git("cat-file", "-t", subtree).strip() == b"tree":  # self.git 값이 비교 기준과 일치하는지 확인한다
                return self.git("rev-parse", subtree).decode("ascii").strip()  # git 호출 결과를 반환한다
        except AuditUnavailable:  # 점검 목록에서 AuditUnavailable를 받아 처리한다
            pass  # 이 분기에서는 추가 처리 없이 진행한다
        return self.revision  # self.revision을 호출부에 반환한다

    def audit_files(self) -> tuple[str, ...]:  # 점검 목록의 audit_files 결과를 tuple[str, ...] 형식으로 반환한다
        present = []  # present 항목을 모을 빈 공간을 준비한다
        for path in KISA_FILES:  # 점검 목록에서 경로를 하나씩 처리한다
            try:  # 점검 목록 작업 중 발생할 예외를 이 범위에서 처리한다
                self.git("cat-file", "-e", f"{self.audit_tree}:{path}")  # 점검 목록에서 git을 호출한다
                present.append(path)  # present에 항목을 추가한다
            except AuditUnavailable:  # 점검 목록에서 AuditUnavailable를 받아 처리한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        if present and len(present) != len(KISA_FILES):  # present 값이 비교 기준과 일치하는지 확인한다
            raise AuditUnavailable("고정 커밋의 KISA 점검 파일 세트가 불완전합니다.")  # 점검 목록에서 AuditUnavailable를 호출부에 전달한다
        return PLAYBOOK_FILES + tuple(present)  # 점검 목록 처리 결과를 호출부에 반환한다

    def unix_support_files(self) -> tuple[str, ...]:  # 점검 목록의 unix_support_files 결과를 tuple[str, ...] 형식으로 반환한다
        root = "files/checks/unix"  # 점검 목록의 루트를 정한다
        listing = self.git("ls-tree", "-rz", self.audit_tree, "--", f"{root}/lib", f"{root}/cce_result.sh")  # git 호출 결과를 listing 값으로 사용한다
        files = []  # 파일 목록 항목을 모을 빈 공간을 준비한다
        for entry in listing.split(b"\0"):  # 점검 목록에서 항목을 하나씩 처리한다
            metadata, _, path = entry.partition(b"\t")  # 메타데이터, _, 경로를 결과에서 나누어 받는다
            if metadata.startswith((b"100644 blob ", b"100755 blob ")) and re.fullmatch(  # metadata.startswith 조건에 따라 점검 목록 처리를 나눈다
                rb"files/checks/unix/(?:cce_result\.sh|lib/[a-z]+\.sh)", path  # 파일 목록을 unix_support_files 처리에 사용한다
            ):  # unix_support_files의 인수 구성을 마친다
                files.append(path.decode("ascii"))  # 파일 목록에 항목을 추가한다
        return tuple(files)  # tuple 호출 결과를 반환한다

    def scan_checks(self) -> list[CceCheck] | None:  # 점검 목록의 scan_checks 결과를 list[CceCheck] | None 형식으로 반환한다
        required = (*PLAYBOOK_FILES, *KISA_FILES, *CCE_FILES)  # 점검 목록의 required를 정한다
        listing = self.git("ls-tree", "-rz", self.audit_tree, "--", *required, "files/checks")  # git 호출 결과를 listing 값으로 사용한다
        paths = set()  # 경로 목록 항목을 모을 빈 공간을 준비한다
        for entry in listing.split(b"\0"):  # 점검 목록에서 항목을 하나씩 처리한다
            metadata, _, path = entry.partition(b"\t")  # 메타데이터, _, 경로를 결과에서 나누어 받는다
            if metadata.startswith((b"100644 blob ", b"100755 blob ")):  # metadata.startswith 조건에 따라 점검 목록 처리를 나눈다
                paths.add(path)  # 경로 목록에 항목을 추가한다
        if CCE_FILES[0].encode() not in paths:  # CCE 파일 목록 조건이 성립하지 않는 경우를 처리한다
            return None  # 점검 목록 결과가 없음을 반환한다
        if any(path.encode() not in paths for path in required):  # 점검 목록에서 항목 중 하나라도 조건을 만족하는지 확인한다
            raise AuditUnavailable("고정 커밋에 필요한 CCE 플레이북 또는 분류 파일이 없습니다.")  # 점검 목록에서 AuditUnavailable를 호출부에 전달한다

        checks = []  # 검사 목록 항목을 모을 빈 공간을 준비한다
        seen = set()  # seen 항목을 모을 빈 공간을 준비한다
        try:  # 점검 목록 작업 중 발생할 예외를 이 범위에서 처리한다
            for entry in self.controls():  # 점검 목록에서 항목을 하나씩 처리한다
                scope = entry["scope"]  # 지정한 위치에서 범위를 읽는다
                if scope not in SCRIPT_GROUPS or entry["method"] != "automatic":  # method 값이 비교 기준과 일치하는지 확인한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                code = entry["id"]  # 지정한 위치에서 코드를 읽는다
                directory, prefix = SCRIPT_GROUPS[scope]  # 디렉터리, 접두사를 결과에서 나누어 받는다
                script = None  # 스크립트 값이 아직 없음을 나타낸다
                if re.fullmatch(fr"{prefix}-[0-9]{{2}}", code):  # re.fullmatch 조건에 따라 점검 목록 처리를 나눈다
                    expected = f"files/checks/{directory}/{code}.sh"  # 예상을 현재 값에 맞춰 구성한다
                    script = expected if expected.encode() in paths else None  # 스크립트 값을 결정할 조건을 비교한다
                elif scope == "linux" and code == "linux.auditd.service":  # 범위 값이 비교 기준과 일치하는지 확인한다
                    expected = "files/checks/unix/auditd.sh"  # 점검 목록의 예상을 정한다
                    script = expected if expected.encode() in paths else None  # 스크립트 값을 결정할 조건을 비교한다
                else:  # 점검 목록에서 앞 조건에 해당하지 않는 경우를 처리한다
                    raise ValueError  # 점검 목록에서 ValueError을 호출부에 전달한다
                if script is None and entry.get("built_in") is not True:  # built_in 값이 있는지 확인한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                if code in seen:  # 코드 조건에 따라 점검 목록 처리를 나눈다
                    raise ValueError  # 점검 목록에서 ValueError을 호출부에 전달한다
                seen.add(code)  # seen에 항목을 추가한다
                checks.append(CceCheck(code=code, scope=scope, title=entry["title"], script=script))  # 검사 목록에 항목을 추가한다
        except (ValueError, TypeError, KeyError):  # 점검 목록에서 ValueError, TypeError, KeyError을 받아 처리한다
            raise AuditUnavailable("고정 커밋의 자동 점검 목록 형식을 확인하세요.") from None  # 점검 목록의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        return checks  # 검사 목록을 호출부에 반환한다

    def catalog_ready(self) -> bool:  # 점검 목록에서 catalog_ready 조건을 판정한다
        try:  # 점검 목록 작업 중 발생할 예외를 이 범위에서 처리한다
            return bool(self.scan_checks())  # bool 호출 결과를 반환한다
        except AuditUnavailable:  # 점검 목록에서 AuditUnavailable를 받아 처리한다
            return False  # 점검 목록 조건의 판정 결과를 거짓으로 반환한다

    def sync(self):  # 점검 목록에서 sync 작업을 처리한다
        try:  # 점검 목록 작업 중 발생할 예외를 이 범위에서 처리한다
            self.git("cat-file", "-e", f"{self.revision}^{{commit}}")  # 점검 목록에서 git을 호출한다
        except AuditUnavailable:  # 점검 목록에서 AuditUnavailable를 받아 처리한다
            self.git("fetch", "--no-tags", "origin", self.revision, timeout=45)  # 점검 목록에서 git을 호출한다
        if self.scan_checks() is None:  # self.scan_checks 값이 있는지 확인한다
            raise AuditUnavailable("Unix·Web·DB 점검 플레이북이 포함된 Git 커밋을 지정하세요.")  # 점검 목록에서 AuditUnavailable를 호출부에 전달한다
