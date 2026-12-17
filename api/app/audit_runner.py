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
from pathlib import Path
from tempfile import TemporaryDirectory


from .audit_models import AuditProgress, AuditRun, FixDescription, FixResult, NodeSettings, Observation, is_dbms
from .audit_source import AuditUnavailable, REPOSITORIES

from .audit.catalog import (
    PLAYBOOK_FILES,
    CONTROL_CATALOG,
    FIX_INDEX,
    FIX_PIN,
    WEB_FIX_INDEX,
    WEB_FIX_PIN,
    DBMS_FIX_INDEX,
    DBMS_FIX_PIN,
    FIX_HELPER,
    FIX_TASK,
    KISA_FILES,
    CCE_FILES,
    SCRIPT_GROUPS,
    FIX_PLAYBOOK,
    DEFAULT_AUDIT_KEY,
    CCE_BASELINE_ENV,
    REQUIRED_BASELINE,
    FixSource,
    FixIndexCache,
    FIX_SOURCES,
    fix_repository,
    AuditSettings,
)
from .audit.targets import (
    vmware_nodes,
    automatic_audit_targets,
    automatic_stack_entry,
    automatic_stack_nodes,
    audit_nodes,
    load_settings,
)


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
    *, on_progress: Callable[[AuditProgress], None] | None = None,
    unix_fix: dict | None = None, capture_fix_failure: bool = False,
) -> bytes:
    if os.name != "posix":
        raise AuditUnavailable("Ansible 점검 워커는 Linux MGMT에서 실행하세요.")
    if run.revision != settings.revision or not re.fullmatch(r"[0-9a-f]{40}", run.revision):
        raise AuditUnavailable("점검 커밋이 변경되었습니다. 현재 버전으로 다시 요청하세요.")

    with TemporaryDirectory(prefix="albatross-audit-") as directory:
        root = Path(directory)
        if unix_fix is not None:
            files_to_archive = (FIX_PLAYBOOK, FIX_HELPER,
                                FIX_SOURCES[fix_repository(unix_fix["kisa_control"])].pin, FIX_TASK)
        else:
            files_to_archive = settings.audit_files()
        checks = None if unix_fix is not None else settings.scan_checks()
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
        run_playbook(run, node, settings, FIX_PLAYBOOK, 420, unix_fix={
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
    """승인된 CCE 조치를 실행한다. consent_flag는 미리보기 계획이 요구한 조건부 동의 옵션이다."""
    revision, description = unix_fix_description(settings, code)
    if description.mode != "auto":
        raise AuditUnavailable("이 항목은 운영자가 직접 검토해야 합니다.")
    variables = {"kisa_control": code, "kisa_cce_sha": revision, "kisa_cce_repository": str(settings.repo)}
    if code == "U-38" and operation != "rollback" and any(parameter.name == "allow-services" for parameter in description.inputs):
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
    evidence = run_playbook(run, node, settings, FIX_PLAYBOOK, 420, unix_fix=variables, capture_fix_failure=True)
    try:
        return FixResult.model_validate_json(evidence)
    except ValueError:
        raise AuditUnavailable("CCE 조치 결과를 읽지 못했습니다.") from None
