import io  # 원격 점검에 필요한 io 모듈을 불러온다
import json  # 원격 점검에 필요한 json 모듈을 불러온다
import os  # 원격 점검에 필요한 os 모듈을 불러온다
import re  # 원격 점검에 필요한 re 모듈을 불러온다
import shlex  # 원격 점검에 필요한 shlex 모듈을 불러온다
import signal  # 원격 점검에 필요한 signal 모듈을 불러온다
import subprocess  # 원격 점검에 필요한 subprocess 모듈을 불러온다
import sys  # 원격 점검에 필요한 sys 모듈을 불러온다
import tarfile  # 원격 점검에 필요한 tarfile 모듈을 불러온다
import time  # 원격 점검에 필요한 time 모듈을 불러온다
from collections.abc import Callable  # collections.abc에서 Callable를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from tempfile import TemporaryDirectory  # tempfile에서 TemporaryDirectory를 가져온다


from .audit_models import AuditProgress, AuditRun, FixDescription, FixResult, NodeSettings, Observation, is_dbms  # audit_models에서 AuditProgress 등 7개 이름을 가져온다
from .audit_source import AuditUnavailable, REPOSITORIES  # audit_source에서 AuditUnavailable, REPOSITORIES을 가져온다

from .audit.catalog import (  # audit.catalog 모듈에서 원격 점검에 필요한 이름을 가져온다
    PLAYBOOK_FILES,  # PLAYBOOK_FILES을 관련 항목에 포함한다
    CONTROL_CATALOG,  # CONTROL_CATALOG을 관련 항목에 포함한다
    FIX_INDEX,  # 조치 순번을 관련 항목에 포함한다
    FIX_PIN,  # FIX_PIN을 관련 항목에 포함한다
    WEB_FIX_INDEX,  # Web 조치 순번을 관련 항목에 포함한다
    WEB_FIX_PIN,  # WEB_FIX_PIN을 관련 항목에 포함한다
    DBMS_FIX_INDEX,  # DBMS 조치 순번을 관련 항목에 포함한다
    DBMS_FIX_PIN,  # DBMS_FIX_PIN을 관련 항목에 포함한다
    FIX_HELPER,  # FIX_HELPER을 관련 항목에 포함한다
    FIX_TASK,  # 조치 작업을 관련 항목에 포함한다
    KISA_FILES,  # KISA_FILES을 관련 항목에 포함한다
    CCE_FILES,  # CCE 파일 목록을 관련 항목에 포함한다
    SCRIPT_GROUPS,  # 스크립트 그룹 목록을 관련 항목에 포함한다
    FIX_PLAYBOOK,  # FIX_PLAYBOOK을 관련 항목에 포함한다
    DEFAULT_AUDIT_KEY,  # 기본 점검 키를 관련 항목에 포함한다
    CCE_BASELINE_ENV,  # CCE 기준값 환경변수를 관련 항목에 포함한다
    REQUIRED_BASELINE,  # REQUIRED_BASELINE를 관련 항목에 포함한다
    FixSource,  # 조치 원본을 관련 항목에 포함한다
    FixIndexCache,  # 조치 순번 캐시를 관련 항목에 포함한다
    FIX_SOURCES,  # FIX_SOURCES을 관련 항목에 포함한다
    fix_repository,  # 조치 저장소를 관련 항목에 포함한다
    AuditSettings,  # 점검 설정을 관련 항목에 포함한다
)  # 원격 점검의 인수 구성을 마친다
from .audit.targets import (  # audit.targets 모듈에서 원격 점검에 필요한 이름을 가져온다
    vmware_nodes,  # vmware_nodes을 관련 항목에 포함한다
    automatic_audit_targets,  # 자동 점검 대상 목록을 관련 항목에 포함한다
    automatic_stack_entry,  # 자동 스택 항목을 관련 항목에 포함한다
    automatic_stack_nodes,  # 자동 스택 노드 목록을 관련 항목에 포함한다
    audit_nodes,  # 점검 노드 목록을 관련 항목에 포함한다
    load_settings,  # load_settings을 관련 항목에 포함한다
)  # 원격 점검의 인수 구성을 마친다


def write_inventory(path: Path, run: AuditRun, node: NodeSettings, settings: AuditSettings, variables: dict | None = None):  # 원격 점검에서 인벤토리를 기록한다
    known_hosts = settings.known_hosts  # 원격 점검의 known_hosts을 정한다
    private_key = settings.private_key  # 원격 점검의 사설 키를 정한다
    proxy_options = []  # 프록시 옵션 항목을 모을 빈 공간을 준비한다
    if node.ssm:  # node.ssm 조건에 따라 원격 점검 처리를 나눈다
        private_key = private_key or settings.ssm_private_key  # 사설 키 값을 결정할 조건을 비교한다
        directory = os.getenv("MGMT_AUDIT_SSM_DIR", "")  # 디렉터리를 MGMT_AUDIT_SSM_DIR에서 읽는다
        relay = Path(directory) / node.ssm.socket_name  # Path 호출 결과를 relay 값으로 사용한다
        if (not directory or not relay.is_socket() or node.ssm.node_id != run.node_id  # 디렉터리 값이 비교 기준과 일치하는지 확인한다
                or private_key is None):  # 앞 조건이 거짓이면 이 조건도 검사한다
            raise AuditUnavailable("이 EC2의 CCE용 SSM 연결과 SSH 키를 확인하세요.")  # 원격 점검에서 AuditUnavailable를 호출부에 전달한다
        known_hosts = path.parent / "ssm-known-hosts"  # 원격 점검의 known_hosts을 정한다
        known_hosts.write_text(f"{run.node_id} {node.ssm.host_key}\n", encoding="utf-8")  # 원격 점검에서 write_text을 호출한다
        proxy = shlex.join([sys.executable, str(Path(__file__).with_name("audit_ssh_proxy.py")), str(relay)])  # join 호출 결과를 프록시 값으로 사용한다
        proxy_options = ["-o", f"ProxyCommand={proxy}", "-o", "ConnectTimeout=25"]  # 원격 점검의 프록시 옵션을 정한다
    elif private_key is None and settings.ssm_private_key is not None:  # 사설 키 값이 있는지 확인한다
        raise AuditUnavailable("수동 등록한 노드에 사용할 CCE SSH 키를 설정하세요.")  # 원격 점검에서 AuditUnavailable를 호출부에 전달한다
    ssh_args = [  # 원격 점검의 SSH 인수를 정한다
        "-o", "StrictHostKeyChecking=yes",  # StrictHostKeyChecking을 write_inventory 처리에 사용한다
        "-o", f"UserKnownHostsFile={known_hosts}",  # UserKnownHostsFile를 write_inventory 처리에 사용한다
        "-o", f"HostKeyAlias={run.node_id}",  # HostKeyAlias을 write_inventory 처리에 사용한다
        "-o", "BatchMode=yes",  # BatchMode를 write_inventory 처리에 사용한다
        "-o", "PreferredAuthentications=publickey",  # PreferredAuthentications을 write_inventory 처리에 사용한다
        "-o", "ForwardAgent=no",  # ForwardAgent을 write_inventory 처리에 사용한다
        *proxy_options,  # 프록시 옵션을 write_inventory 처리에 사용한다
    ]  # write_inventory의 값 구성을 마친다
    if private_key:  # 사설 키 조건에 따라 원격 점검 처리를 나눈다
        identity = path.parent / "identity"  # 원격 점검의 식별 정보를 정한다
        identity.write_bytes(private_key.read_bytes())  # 원격 점검에서 write_bytes을 호출한다
        identity.chmod(0o600)  # 원격 점검에서 chmod를 호출한다
        ssh_args.extend(["-i", str(identity), "-o", "IdentitiesOnly=yes"])  # SSH 인수에 항목을 추가한다

    payload = {"all": {"hosts": {"target": {  # 원격 점검의 전송 데이터를 정한다
        "ansible_connection": "ssh",  # Ansible 연결 항목에 대응하는 값을 지정한다
        "ansible_host": str(node.address),  # Ansible 호스트 항목에 대응하는 값을 지정한다
        "ansible_user": node.ssh_user,  # Ansible 사용자 항목에 대응하는 값을 지정한다
        "ansible_port": node.ssh_port,  # Ansible 포트 항목에 대응하는 값을 지정한다
        "ansible_ssh_common_args": shlex.join(ssh_args),  # ansible_ssh_common_args 항목에 대응하는 값을 지정한다
        "albatross_report_path": str(path.parent / "report.json"),  # albatross_report_path 항목에 대응하는 값을 지정한다
        "albatross_audit_scope": run.audit_scope,  # albatross_audit_scope 항목에 대응하는 값을 지정한다
        **(variables or {}),  # 변수 목록을 write_inventory 처리에 사용한다
    }}}}  # write_inventory의 처리 범위를 닫는다
    path.write_text(json.dumps(payload), encoding="utf-8")  # 원격 점검에서 write_text을 호출한다


def cce_baseline() -> dict:  # 원격 점검의 cce_baseline 결과를 dict 형식으로 반환한다
    """MGMT_CCE_BASELINE_FILE의 항목별 점검 기준값을 읽는다. 지정하지 않았거나 파일이 없으면 빈 기준값으로 점검한다."""  # 원격 점검 모듈의 책임을 문서화한다
    location = os.environ.get(CCE_BASELINE_ENV)  # location을 실행 환경에서 읽는다
    if not location:  # location 조건이 성립하지 않는 경우를 처리한다
        return {}  # 원격 점검 처리 결과를 호출부에 반환한다
    try:  # 원격 점검 작업 중 발생할 예외를 이 범위에서 처리한다
        data = json.loads(Path(location).read_text(encoding="utf-8"))  # JSON을 해석해 데이터를 얻는다
    except FileNotFoundError:  # 원격 점검에서 FileNotFoundError을 받아 처리한다
        return {}  # 원격 점검 처리 결과를 호출부에 반환한다
    except (OSError, ValueError):  # 원격 점검에서 OSError, ValueError을 받아 처리한다
        raise AuditUnavailable(f"CCE 점검 기준값 파일({CCE_BASELINE_ENV})을 읽지 못했습니다.") from None  # 원격 점검의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    if not isinstance(data, dict):  # 원격 점검에서 예상한 자료형과 다른지 확인한다
        raise AuditUnavailable(f"CCE 점검 기준값 파일({CCE_BASELINE_ENV})은 항목 코드별 JSON 객체여야 합니다.")  # 원격 점검에서 AuditUnavailable를 호출부에 전달한다
    return data  # 데이터를 호출부에 반환한다


def build_cce_archive(root: Path, scripts: list[dict], unix_support: tuple[str, ...]) -> Path:  # 원격 점검에서 CCE 보관 파일을 구성한다
    files = {  # 원격 점검의 파일 목록을 정한다
        name: f"files/{name}"  # 이름 필드의 자료형을 지정한다
        for name in ("audit_node.py", "cce_checks.py", "kisa_controls.py", "kisa_controls.json")  # 원격 점검에서 이름을 하나씩 처리한다
    }  # build_cce_archive의 처리 범위를 닫는다
    files.update({f"{script['code']}.sh": script["script"] for script in scripts})  # 파일 목록을 갱신한다
    for source in FIX_SOURCES.values():  # 원격 점검에서 원본을 하나씩 처리한다
        if (root / source.index).is_file():  # 루트 조건에 따라 원격 점검 처리를 나눈다
            files[Path(source.index).name] = source.index  # 파일 목록에 키별 값을 기록한다
    files.update({path.removeprefix("files/checks/unix/"): path for path in unix_support})  # 파일 목록을 갱신한다
    destination = root / "cce-stage.tar.gz"  # 원격 점검의 destination을 정한다
    with tarfile.open(destination, "w:gz") as archive:  # 원격 점검 처리 후 자원을 정리할 수 있게 범위를 정한다
        if any(name.startswith("lib/") for name in files):  # 원격 점검에서 항목 중 하나라도 조건을 만족하는지 확인한다
            library = tarfile.TarInfo("lib")  # TarInfo 호출 결과를 library 값으로 사용한다
            library.type = tarfile.DIRTYPE  # 원격 점검의 library.type를 정한다
            library.mode = 0o700  # 원격 점검의 library.mode를 정한다
            archive.addfile(library)  # 원격 점검에서 addfile를 호출한다
        for name, relative in files.items():  # 원격 점검에서 name, relative를 하나씩 처리한다
            with (root / relative).open("rb") as source:  # 원격 점검 처리 후 자원을 정리할 수 있게 범위를 정한다
                member = tarfile.TarInfo(name)  # TarInfo 호출 결과를 member 값으로 사용한다
                member.size = os.fstat(source.fileno()).st_size  # fstat 호출 결과를 member.size 값으로 사용한다
                member.mode = 0o600  # 원격 점검의 member.mode를 정한다
                archive.addfile(member, source)  # 원격 점검에서 addfile를 호출한다
    destination.chmod(0o600)  # 원격 점검에서 chmod를 호출한다
    return destination  # destination을 호출부에 반환한다


# 같은 설정 파일이나 권한 정책을 함께 쓰는 항목만 추가로 확인한다.
RELATED_CONTROLS = (
    {"U-02", "U-03"}, {"U-05", "U-10"}, {"WEB-20", "WEB-21"},
    {"WEB-04", "WEB-06", "WEB-11", "WEB-12", "WEB-14"},
    {"D-01", "D-02", "D-03", "D-06"}, {"D-04", "D-11", "D-20"},
)


def recheck_controls(code):
    return next((group for group in RELATED_CONTROLS if code in group), {code})


def supports_guard(settings):
    """이전 보고서는 원래 커밋의 플레이북으로 재확인과 적용을 각각 실행한다."""
    try:
        task = settings.git("show", f"{settings.audit_tree}:{FIX_TASK}")
        return b"albatross_guard_path" in task and b"--guard" in task
    except AuditUnavailable:
        return False


def run_playbook(  # 원격 점검에서 playbook을 실행한다
    run: AuditRun, node: NodeSettings, settings: AuditSettings, playbook: str, timeout: int,  # 실행 필드의 자료형을 지정한다
    *, on_progress: Callable[[AuditProgress], None] | None = None,  # on_progress을 run_playbook 처리에 사용한다
    unix_fix: dict | None = None, capture_fix_failure: bool = False,
    on_confirm: Callable[[FixResult], None] | None = None,  # 원격 점검의 Unix 조치를 정한다
) -> bytes:  # run_playbook 호출부에서 받을 반환 형식을 지정한다
    if os.name != "posix":  # os.name 값이 비교 기준과 일치하는지 확인한다
        raise AuditUnavailable("Ansible 점검 워커는 Linux MGMT에서 실행하세요.")  # 원격 점검에서 AuditUnavailable를 호출부에 전달한다
    if run.revision != settings.revision or not re.fullmatch(r"[0-9a-f]{40}", run.revision):  # run.revision 값이 비교 기준과 일치하는지 확인한다
        raise AuditUnavailable("점검 커밋이 변경되었습니다. 현재 버전으로 다시 요청하세요.")  # 원격 점검에서 AuditUnavailable를 호출부에 전달한다

    with TemporaryDirectory(prefix="albatross-audit-") as directory:  # 원격 점검 처리 후 자원을 정리할 수 있게 범위를 정한다
        root = Path(directory)  # Path 호출 결과를 루트 값으로 사용한다
        if unix_fix is not None:  # Unix 조치 값이 있는지 확인한다
            files_to_archive = (FIX_PLAYBOOK, FIX_HELPER,  # 원격 점검의 files_to_archive를 정한다
                                FIX_SOURCES[fix_repository(unix_fix["kisa_control"])].pin, FIX_TASK)  # FIX_SOURCES을 run_playbook 처리에 사용한다
        else:  # 원격 점검에서 앞 조건에 해당하지 않는 경우를 처리한다
            files_to_archive = settings.audit_files()  # audit_files 호출 결과를 files_to_archive 값으로 사용한다
        checks = None if unix_fix is not None else settings.scan_checks()  # 검사 목록 값을 결정할 조건을 비교한다
        if run.recheck_code and checks is not None:
            selected = recheck_controls(run.recheck_code)
            checks = [check for check in checks if check.code in selected and check.scope == run.audit_scope]
            if not any(check.code == run.recheck_code for check in checks):
                raise AuditUnavailable("고정 커밋에 조치 항목의 점검 스크립트가 없습니다.")
        scripts = [check.model_dump() for check in checks or [] if check.script]  # 스크립트 목록 값을 결정할 조건을 비교한다
        bundled = checks is not None and b"albatross_cce_archive" in settings.git(  # 동봉한 값을 결정할 조건을 비교한다
            "show", f"{settings.audit_tree}:audit.yml"  # show를 run_playbook 처리에 사용한다
        )  # run_playbook의 인수 구성을 마친다
        if bundled and run.audit_scope != "auto":  # 동봉한 값이 비교 기준과 일치하는지 확인한다
            scripts = [script for script in scripts if script["scope"] == run.audit_scope]  # 스크립트 목록 값을 결정할 조건을 비교한다
        if checks is not None:  # 검사 목록 값이 있는지 확인한다
            unix_support = settings.unix_support_files() if any(script["scope"] == "linux" for script in scripts) else ()  # unix_support 값을 결정할 조건을 비교한다
            files_to_archive = (*files_to_archive, *CCE_FILES, *unix_support, *(script["script"] for script in scripts))  # files_to_archive 값을 결정할 조건을 비교한다
            for source in FIX_SOURCES.values():  # 원격 점검에서 원본을 하나씩 처리한다
                if settings.git("ls-tree", settings.audit_tree, "--", source.index).strip():  # settings.git 조건에 따라 원격 점검 처리를 나눈다
                    files_to_archive += (source.index,)  # files_to_archive를 run_playbook 처리에 사용한다
        archive = settings.git("archive", "--format=tar", settings.audit_tree, *files_to_archive)  # git 호출 결과를 보관 파일 값으로 사용한다
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:  # 원격 점검 처리 후 자원을 정리할 수 있게 범위를 정한다
            files.extractall(root, filter="data")  # 원격 점검에서 extractall을 호출한다
        inventory = root / "inventory.yml"  # 원격 점검의 인벤토리를 정한다
        result_file = root / "report.json"  # 원격 점검의 결과 파일을 정한다
        progress_file = root / "progress.json"  # 원격 점검의 진행률 파일을 정한다
        variables = None  # 변수 목록 값이 아직 없음을 나타낸다
        if unix_fix is not None:  # Unix 조치 값이 있는지 확인한다
            result_file = root / "cce-fix.json"  # 원격 점검의 결과 파일을 정한다
            variables = {**unix_fix, "albatross_change_path": str(result_file)}  # 원격 점검의 변수 목록을 정한다
            # 워커 전용 임시 디렉터리는 실행이 끝날 때 자동 정리된다.
            variables["albatross_fix_directory"] = str(root / "staging")
            (root / "staging").mkdir(mode=0o700)
            if on_confirm is not None:
                variables["albatross_guard_path"] = str(root / "confirm.json")
        elif checks is not None:  # 검사 목록 값이 있는지 확인한다
            variables = {"albatross_cce_codes": [check.code for check in checks],  # 변수 목록 값을 결정할 조건을 비교한다
                         "albatross_progress_path": str(progress_file),  # albatross_progress_path 항목에 대응하는 값을 지정한다
                         "albatross_cce_baseline": cce_baseline()}  # albatross_cce_baseline 항목에 대응하는 값을 지정한다
            if bundled:  # 동봉한 조건에 따라 원격 점검 처리를 나눈다
                variables["albatross_cce_archive"] = str(build_cce_archive(root, scripts, unix_support))  # 변수 목록에 키별 값을 기록한다
            else:  # 원격 점검에서 앞 조건에 해당하지 않는 경우를 처리한다
                variables.update(albatross_cce_scripts=scripts, albatross_cce_unix_support=unix_support)  # 변수 목록을 갱신한다
            # 짧은 재점검은 DB에 단계가 보이므로 별도의 진행 파일 전송을 생략한다.
            if run.recheck_code and bundled:
                variables.pop("albatross_progress_path")
        write_inventory(inventory, run, node, settings, variables)  # 원격 점검에서 write_inventory를 호출한다
        control_directory = root / "ssh"  # 원격 점검의 control_directory를 정한다
        control_directory.mkdir(mode=0o700)  # 원격 점검에서 mkdir을 호출한다
        config = root / "ansible.cfg"  # 원격 점검의 설정을 정한다
        config.write_text(  # 원격 점검에서 write_text을 호출한다
            "[defaults]\nhost_key_checking = True\ninterpreter_python = auto_silent\n"  # defaults을 run_playbook 처리에 사용한다
            "[ssh_connection]\npipelining = True\n"  # SSH 연결을 run_playbook 처리에 사용한다
            "ssh_args = -o ControlMaster=auto -o ControlPersist=120s\n"  # SSH 인수를 run_playbook 처리에 사용한다
            f"control_path_dir = {control_directory}\n",  # control_path_dir을 run_playbook 처리에 사용한다
            encoding="utf-8",  # 원격 점검의 encoding을 정한다
        )  # run_playbook의 인수 구성을 마친다
        env = {  # 원격 점검의 환경변수를 정한다
            key: value for key, value in os.environ.items()  # 키 필드의 자료형을 지정한다
            if not key.startswith("ANSIBLE_") and key != "MGMT_DB_DSN"  # key.startswith 값이 비교 기준과 일치하는지 확인한다
        }  # run_playbook의 처리 범위를 닫는다
        env["ANSIBLE_CONFIG"] = str(config)  # 환경변수에 키별 값을 기록한다
        try:  # 원격 점검 작업 중 발생할 예외를 이 범위에서 처리한다
            with subprocess.Popen(  # 원격 점검 처리 후 자원을 정리할 수 있게 범위를 정한다
                ["ansible-playbook", "-i", str(inventory), str(root / playbook)],  # Ansible를 run_playbook 처리에 사용한다
                cwd=root, env=env, start_new_session=True, stdin=subprocess.DEVNULL,  # 원격 점검의 cwd를 정한다
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,  # 원격 점검의 stdout을 정한다
            ) as proc:  # proc를 run_playbook 처리에 사용한다
                try:  # 원격 점검 작업 중 발생할 예외를 이 범위에서 처리한다
                    status = wait_for_playbook(
                        proc, timeout, progress_file, on_progress if checks is not None and not run.recheck_code else None,
                        on_confirm=on_confirm,
                    )
                except subprocess.TimeoutExpired:  # 원격 점검에서 TimeoutExpired를 받아 처리한다
                    try:  # 원격 점검 작업 중 발생할 예외를 이 범위에서 처리한다
                        os.killpg(proc.pid, signal.SIGKILL)  # 원격 점검에서 killpg을 호출한다
                    except ProcessLookupError:  # 원격 점검에서 ProcessLookupError을 받아 처리한다
                        pass  # 이 분기에서는 추가 처리 없이 진행한다
                    raise AuditUnavailable("Ansible 작업 시간이 초과되었습니다. 대상 상태를 확인하세요.") from None  # 원격 점검의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
            if status:  # 상태 조건에 따라 원격 점검 처리를 나눈다
                if unix_fix is not None and result_file.is_file():  # Unix 조치 값이 있는지 확인한다
                    if capture_fix_failure:  # capture_fix_failure 조건에 따라 원격 점검 처리를 나눈다
                        return result_file.read_bytes()  # read_bytes 호출 결과를 반환한다
                    result = json.loads(result_file.read_bytes())  # JSON을 해석해 결과를 얻는다
                    message = result.get("message") or result["reason_code"]  # 메시지를 읽고 키가 없을 때의 처리를 정한다
                    raise AuditUnavailable(f"CCE 조치 {result['outcome']}: {message}"[:1024])  # 원격 점검 처리를 중단하고 outcome 오류를 알린다
                raise AuditUnavailable("Ansible 작업에 실패했습니다. SSH 호스트 키, 연결과 sudo 권한을 확인하세요.")  # 원격 점검에서 AuditUnavailable를 호출부에 전달한다
            return result_file.read_bytes()  # read_bytes 호출 결과를 반환한다
        except (OSError, ValueError):  # 원격 점검에서 OSError, ValueError을 받아 처리한다
            raise AuditUnavailable("점검 워커 실행 환경 또는 결과 파일을 확인하세요.") from None  # 원격 점검의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


def confirm_before_apply(proc, timeout, guard_file, on_confirm):
    """실행별 비공개 디렉터리에서 컨트롤러와 한 번만 승인 결과를 주고받는다."""
    deadline = time.monotonic() + timeout
    while not guard_file.is_file():
        if proc.poll() is not None:
            raise AuditUnavailable("조치 전 재확인이 완료되지 않았습니다. 변경 계획과 대상 연결을 확인하세요.")
        if time.monotonic() >= deadline:
            raise subprocess.TimeoutExpired("ansible-playbook", timeout)
        time.sleep(0.08)
    try:
        fresh = FixResult.model_validate_json(guard_file.read_bytes())
        on_confirm(fresh)
        guard_file.with_suffix(".approved").touch(mode=0o600, exist_ok=False)
    except Exception:
        guard_file.with_suffix(".rejected").touch(mode=0o600)
        proc.wait(timeout=max(1, deadline - time.monotonic()))
        raise
    return proc.wait(timeout=max(1, deadline - time.monotonic()))


def wait_for_playbook(proc, timeout, progress_file, on_progress, *, on_confirm=None):
    if on_confirm is not None:
        return confirm_before_apply(proc, timeout, progress_file.parent / "confirm.json", on_confirm)
    if on_progress is None:  # on_progress 값이 있는지 확인한다
        return proc.wait(timeout=timeout)  # wait 호출 결과를 반환한다
    deadline = time.monotonic() + timeout  # 현재 시점을 마감 시각 값으로 기록한다
    previous = None  # 이전 값이 아직 없음을 나타낸다
    while True:  # 원격 점검의 반복을 계속할 조건을 확인한다
        remaining = deadline - time.monotonic()  # 현재 시점을 remaining 값으로 기록한다
        if remaining <= 0:  # remaining 조건에 따라 원격 점검 처리를 나눈다
            raise subprocess.TimeoutExpired("ansible-playbook", timeout)  # 원격 점검 처리를 중단하고 ansible-playbook 오류를 알린다
        try:  # 원격 점검 작업 중 발생할 예외를 이 범위에서 처리한다
            status = proc.wait(timeout=min(remaining, 0.45))  # wait 호출 결과를 상태 값으로 사용한다
        except subprocess.TimeoutExpired:  # 원격 점검에서 TimeoutExpired를 받아 처리한다
            status = None  # 상태 값이 아직 없음을 나타낸다
        try:  # 원격 점검 작업 중 발생할 예외를 이 범위에서 처리한다
            progress = AuditProgress.model_validate_json(progress_file.read_bytes())  # model_validate_json 호출 결과를 진행률 값으로 사용한다
        except (OSError, ValueError):  # 원격 점검에서 OSError, ValueError을 받아 처리한다
            progress = None  # 진행률 값이 아직 없음을 나타낸다
        if progress is not None and progress != previous:  # 진행률 값이 있는지 확인한다
            on_progress(progress)  # 원격 점검에서 on_progress을 호출한다
            previous = progress  # 원격 점검의 이전을 정한다
        if status is not None:  # 상태 값이 있는지 확인한다
            return status  # 상태를 호출부에 반환한다


def collect_report(  # 원격 점검에서 보고서를 수집한다
    run: AuditRun, node: NodeSettings, settings: AuditSettings, *, on_progress: Callable[[AuditProgress], None] | None = None,  # 실행 값이 아직 없음을 나타낸다
) -> Observation:  # collect_report 호출부에서 받을 반환 형식을 지정한다
    auditd = run.kind == "repair" and run.web16_plan_id is None  # auditd 값을 결정할 조건을 비교한다
    if auditd:  # auditd 조건에 따라 원격 점검 처리를 나눈다
        try:  # 원격 점검 작업 중 발생할 예외를 이 범위에서 처리한다
            index = json.loads(settings.git("show", f"{settings.audit_tree}:{FIX_INDEX}"))  # JSON을 해석해 순번을 얻는다
            if index["revision"] != settings.fix_pin() or "linux.auditd.service" not in index["controls"]:  # 리비전 값이 비교 기준과 일치하는지 확인한다
                raise ValueError  # 원격 점검에서 ValueError을 호출부에 전달한다
        except (ValueError, KeyError, TypeError, AuditUnavailable):  # 원격 점검에서 ValueError, KeyError, TypeError을 받아 처리한다
            raise AuditUnavailable("승인된 CCE-UNIX 스냅샷을 동기화한 뒤 auditd를 조치하세요.") from None  # 원격 점검의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        run_playbook(run, node, settings, FIX_PLAYBOOK, 420, unix_fix={  # 원격 점검에서 run_playbook을 호출한다
            "kisa_control": "linux.auditd.service", "kisa_apply": True,  # kisa_control 항목에 대응하는 값을 지정한다
            "kisa_cce_sha": index["revision"], "kisa_cce_repository": str(settings.repo),  # kisa_cce_sha 항목에 대응하는 값을 지정한다
        })  # collect_report의 처리 범위를 닫는다
    playbook = "recheck.yml" if auditd else "audit.yml"  # 조건에 맞춰 playbook을 선택한다
    evidence = run_playbook(run, node, settings, playbook, 240, on_progress=on_progress)  # run_playbook 호출 결과를 판정 근거 값으로 사용한다
    try:  # 원격 점검 작업 중 발생할 예외를 이 범위에서 처리한다
        report = Observation.model_validate_json(evidence)  # model_validate_json 호출 결과를 보고서 값으로 사용한다
    except ValueError:  # 원격 점검에서 ValueError을 받아 처리한다
        raise AuditUnavailable("점검 워커 실행 환경 또는 결과 파일을 확인하세요.") from None  # 원격 점검의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    if report.audit_scope != run.audit_scope:  # report.audit_scope 값이 비교 기준과 일치하는지 확인한다
        raise AuditUnavailable("고정된 점검 스크립트가 선택한 점검 범위의 결과를 반환하지 않았습니다.")  # 원격 점검에서 AuditUnavailable를 호출부에 전달한다
    return report.model_copy(update={"address": node.address, "source_revisions": settings.repository_revisions()})  # model_copy 호출 결과를 반환한다


def missing_baseline(code: str) -> str | None:  # 원격 점검의 missing_baseline 결과를 str | None 형식으로 반환한다
    """조치에 필요한 CCE-DBMS 기준값이 없으면 이유를 돌려준다. UNIX 항목에는 적용하지 않는다."""  # 원격 점검 모듈의 책임을 문서화한다
    if code not in REQUIRED_BASELINE:  # 코드 조건이 성립하지 않는 경우를 처리한다
        return None  # 원격 점검 결과가 없음을 반환한다
    entry = cce_baseline().get(code)  # cce_baseline 호출 결과를 항목 값으로 사용한다
    missing = [key for key in REQUIRED_BASELINE[code] if not (isinstance(entry, dict) and entry.get(key))]  # 누락된 값을 결정할 조건을 비교한다
    return f"{code} 조치에 필요한 기준값({', '.join(missing)})이 없습니다. CCE 점검 기준값 파일을 확인하세요." if missing else None  # 원격 점검 처리 결과를 호출부에 반환한다


def unix_fix_description(settings: AuditSettings, code: str) -> tuple[str, FixDescription]:  # 원격 점검의 unix_fix_description 결과를 tuple[str, FixDescription] 형식으로 반환한다
    repo_id = fix_repository(code)  # fix_repository 호출 결과를 저장소 ID 값으로 사용한다
    try:  # 원격 점검 작업 중 발생할 예외를 이 범위에서 처리한다
        index = json.loads(settings.git("show", f"{settings.audit_tree}:{FIX_SOURCES[repo_id].index}"))  # JSON을 해석해 순번을 얻는다
        revision = index["revision"]  # 지정한 위치에서 리비전을 읽는다
        if revision != settings.fix_pin(repo_id):  # 리비전 값이 비교 기준과 일치하는지 확인한다
            raise ValueError  # 원격 점검에서 ValueError을 호출부에 전달한다
        return revision, FixDescription.model_validate(index["controls"][code])  # 원격 점검 처리 결과를 호출부에 반환한다
    except (AuditUnavailable, KeyError, TypeError, ValueError):  # 원격 점검에서 AuditUnavailable, KeyError, TypeError을 받아 처리한다
        raise AuditUnavailable(f"승인된 {REPOSITORIES[repo_id].name} 조치 스냅샷을 동기화하세요.") from None  # 원격 점검의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


def collect_unix_fix(run, node, settings, code, operation, *, consent=False, backup_id=None, consent_flag=None, on_confirm=None):  # 원격 점검에서 Unix 조치를 수집한다
    """승인된 CCE 조치를 실행한다. consent_flag는 미리보기 계획이 요구한 조건부 동의 옵션이다."""  # 원격 점검 모듈의 책임을 문서화한다
    revision, description = unix_fix_description(settings, code)  # 리비전, 설명을 결과에서 나누어 받는다
    if description.mode != "auto":  # description.mode 값이 비교 기준과 일치하는지 확인한다
        raise AuditUnavailable("이 항목은 운영자가 직접 검토해야 합니다.")  # 원격 점검에서 AuditUnavailable를 호출부에 전달한다
    variables = {"kisa_control": code, "kisa_cce_sha": revision, "kisa_cce_repository": str(settings.repo)}  # 원격 점검의 변수 목록을 정한다
    if code == "U-38" and operation != "rollback" and any(parameter.name == "allow-services" for parameter in description.inputs):  # 코드 값이 비교 기준과 일치하는지 확인한다
        entry = cce_baseline().get(code, {})  # cce_baseline 호출 결과를 항목 값으로 사용한다
        args = entry.get("args", []) if isinstance(entry, dict) else []  # 인수를 읽고 키가 없을 때의 처리를 정한다
        if args != []:  # 인수 값이 비교 기준과 일치하는지 확인한다
            if not (isinstance(args, list) and len(args) == 2 and args[0] == "--allow-services"  # 원격 점검 값의 자료형을 검사한다
                    and isinstance(args[1], str) and re.fullmatch(r"[A-Za-z0-9@._-]+(,[A-Za-z0-9@._-]+)*", args[1])):  # isinstance 조건도 함께 만족해야 한다
                raise AuditUnavailable("U-38 허용 서비스 목록을 확인하세요.")  # 원격 점검에서 AuditUnavailable를 호출부에 전달한다
            variables["kisa_inputs"] = {"allow-services": args[1]}  # 변수 목록에 키별 값을 기록한다
    if is_dbms(code):  # is_dbms 조건에 따라 원격 점검 처리를 나눈다
        if operation != "rollback" and (reason := missing_baseline(code)):  # operation 값이 비교 기준과 일치하는지 확인한다
            raise AuditUnavailable(reason)  # 원격 점검에서 AuditUnavailable를 호출부에 전달한다
        entry = cce_baseline().get(code)  # cce_baseline 호출 결과를 항목 값으로 사용한다
        if isinstance(entry, dict):  # 원격 점검 값의 자료형을 검사한다
            variables["kisa_baseline"] = {code: entry}  # 변수 목록에 키별 값을 기록한다
    if operation == "apply":  # operation 값이 비교 기준과 일치하는지 확인한다
        flag = description.consent_flag or (consent_flag if is_dbms(code) else None)  # flag 값을 결정할 조건을 비교한다
        if (description.requires_consent or flag) and not consent:  # description.requires_consent 조건이 성립하지 않는 경우를 처리한다
            raise AuditUnavailable("조치 영향에 대한 명시적 동의가 필요합니다.")  # 원격 점검에서 AuditUnavailable를 호출부에 전달한다
        variables["kisa_apply"] = True  # 변수 목록에 키별 값을 기록한다
        if flag and consent:  # flag 조건에 따라 원격 점검 처리를 나눈다
            variables["kisa_" + flag[2:].replace("-", "_")] = True  # 변수 목록에 키별 값을 기록한다
    elif operation == "rollback":  # operation 값이 비교 기준과 일치하는지 확인한다
        variables.update(kisa_rollback=True, kisa_backup_id=backup_id)  # 변수 목록을 갱신한다
    evidence = run_playbook(run, node, settings, FIX_PLAYBOOK, 420, unix_fix=variables,
                            capture_fix_failure=True, on_confirm=on_confirm)  # run_playbook 호출 결과를 판정 근거 값으로 사용한다
    try:  # 원격 점검 작업 중 발생할 예외를 이 범위에서 처리한다
        return FixResult.model_validate_json(evidence)  # model_validate_json 호출 결과를 반환한다
    except ValueError:  # 원격 점검에서 ValueError을 받아 처리한다
        raise AuditUnavailable("CCE 조치 결과를 읽지 못했습니다.") from None  # 원격 점검의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
