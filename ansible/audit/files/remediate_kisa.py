"""Apply one supported configuration change and re-read the corresponding control."""

import argparse
import fcntl
import json
import os
import shutil
import stat
import time
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from audit_node import nginx_finding, os_release, properties, read_command
from kisa_controls import (
    FILE_CONTROLS,
    FILE_REMEDIATIONS,
    NGINX_CONTROLS,
    NGINX_MAIN,
    REMEDIABLE,
    file_metadata,
    nginx_config_dump,
    nginx_configuration,
    nginx_directives,
    nginx_settings,
    postgres_observations,
    postgres_passwords,
    postgres_query,
    supported_linux,
    uid_allowed,
    web_observations,
)

ACTIONABLE = REMEDIABLE


def outcome(control, changed, before, after, message):
    def observation(value):
        return {"status": value[0], "evidence": value[1]}

    return {
        "control": control,
        "changed": changed,
        "before": observation(before),
        "after": observation(after) if after else None,
        "message": message,
    }


def change_metadata(control, apply):
    before = file_metadata(control)
    if before[0] == "unknown":
        raise ValueError("기본 경로 또는 파일 종류를 확인하세요. 판정이 미확인입니다.")
    if before[0] == "pass":
        return outcome(control, False, before, before, "파일이 기준을 충족합니다.")

    paths, limit, owners, optional = FILE_CONTROLS[control]
    if control == "U-21":
        for unit in ("rsyslog.service", "syslog.service"):
            if properties(unit, "User").get("User") not in {None, "", "root"}:
                raise ValueError("별도 사용자로 실행되는 syslog 권한은 운영 정책에 따라 검토하세요.")
    with ExitStack() as opened:
        pending = []
        for path in paths:
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except FileNotFoundError:
                if optional:
                    continue
                raise ValueError("대상 파일이 존재해야 합니다.") from None
            opened.callback(os.close, fd)
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("일반 파일이 아닌 경로나 하드 링크는 직접 검토하세요.")
            mode = stat.S_IMODE(info.st_mode)
            uid = info.st_uid if uid_allowed(info.st_uid, owners) else 0
            if (uid, mode & limit) != (info.st_uid, mode):
                pending.append((fd, info, uid, mode & limit))
        if not apply:
            return outcome(control, False, before, None, f"소유자·권한 수정 대상 {len(pending)}개")

        modified = []
        try:
            for fd, info, uid, mode in pending:
                modified.append((fd, info))
                if uid != info.st_uid:
                    os.fchown(fd, uid, -1)
                os.fchmod(fd, mode)
            after = file_metadata(control)
            if after[0] != "pass":
                raise ValueError("변경 후 권한 검증에 실패했습니다.")
        except (OSError, ValueError):
            for fd, info in reversed(modified):
                os.fchown(fd, info.st_uid, info.st_gid)
                os.fchmod(fd, stat.S_IMODE(info.st_mode))
            raise
    return outcome(control, bool(modified), before, after, "변경 후 파일 메타데이터를 검증했습니다.")


def ensure_command(*args):
    result = read_command(*args, timeout=15)
    if result is None or result.returncode:
        raise ValueError("서비스 설정 검증 또는 reload에 실패했습니다.")


def replace_nginx(content, *, validate=False):
    with NamedTemporaryFile(dir=NGINX_MAIN.parent, prefix=".albatross-kisa-", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_bytes(content)
        info = NGINX_MAIN.stat()
        os.chown(temporary, info.st_uid, info.st_gid)
        shutil.copystat(NGINX_MAIN, temporary)
        if validate:
            ensure_command("/usr/sbin/nginx", "-t", "-c", str(temporary))
        os.replace(temporary, NGINX_MAIN)
    finally:
        temporary.unlink(missing_ok=True)


def nginx_change(control, apply, expected_plan=None):
    ensure_command("systemctl", "is-active", "--quiet", "nginx.service")
    dump = nginx_config_dump(read_command)
    configuration = nginx_configuration(read_command, dump=dump)
    before = web_observations(read_command, nginx_finding, configuration=configuration)[control]
    directive = NGINX_CONTROLS[control]
    settings = list(nginx_settings(configuration, directive))
    if any(path != NGINX_MAIN and item.args != ("off",) for path, item in settings):
        raise ValueError("포함 파일에 활성 설정이 있습니다. 서비스 설정의 원본에서 조치하세요.")
    if control == "WEB-18" and any(
        item.args != ("off",) for _, item in nginx_settings(configuration, "dav_ext_methods")
    ):
        raise ValueError("WebDAV 확장 모듈 설정을 수동으로 검토하세요.")

    info = NGINX_MAIN.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022:
        raise ValueError("표준 Nginx 주 설정 파일의 소유자와 파일 종류를 확인하세요.")
    original = NGINX_MAIN.read_bytes()
    config = original.decode("utf-8")
    parsed = nginx_directives(config)
    edits = [
        (item.start, item.end, f"{directive} off;")
        for _, item in nginx_settings({NGINX_MAIN: parsed}, directive) if item.args != ("off",)
    ]
    if control == "WEB-16" and not any(path == NGINX_MAIN and item.context == ("http",) for path, item in settings):
        if any(path != NGINX_MAIN for path, _ in settings):
            raise ValueError("포함 파일의 server_tokens 상속 위치를 확인하고 설정 원본에서 조치하세요.")
        http = next(item for item in parsed if item.name == "http" and item.block and not item.context)
        edits.append((http.end, http.end, "\n    server_tokens off;"))
    candidate = config
    for start, end, replacement in sorted(edits, reverse=True):
        candidate = candidate[:start] + replacement + candidate[end:]
    updated = candidate.encode("utf-8")
    plan = {}
    if control == "WEB-16":
        plan = {
            "file": str(NGINX_MAIN), "directive": "server_tokens off;", "edits": len(edits),
            "plan_hash": sha256(dump.encode("utf-8") + b"\0" + original + b"\0" + updated).hexdigest(),
        }
        if expected_plan and (expected_plan != plan["plan_hash"] or before[0] != "fail" or not edits):
            raise ValueError("현재 Nginx 설정 또는 판정이 승인한 계획과 달라졌습니다. 다시 점검하고 계획을 확인하세요.")
    if not edits:
        return {**outcome(control, False, before, before, "수정할 주 설정 항목이 없습니다."), **plan}
    if not apply:
        return {**outcome(control, False, before, None, f"Nginx 주 설정에서 {directive} 변경 {len(edits)}건"), **plan}

    if NGINX_MAIN.read_bytes() != original or (expected_plan and nginx_config_dump(read_command) != dump):
        raise ValueError("Nginx 설정이 동시에 변경됐습니다. 다시 읽어 조치하세요.")
    replace_nginx(updated, validate=True)
    try:
        ensure_command("/usr/sbin/nginx", "-t")
        ensure_command("systemctl", "reload", "nginx.service")
        for _ in range(6):
            after = web_observations(read_command, nginx_finding)[control]
            if after[0] == "pass":
                break
            time.sleep(0.25)
        if after[0] != "pass":
            raise ValueError("reload 후 선택한 항목을 검증하지 못했습니다.")
    except (OSError, ValueError):
        if NGINX_MAIN.read_bytes() != updated:
            raise ValueError("reload 중 설정 파일이 변경됐습니다. 현재 설정과 원본을 확인하세요.") from None
        replace_nginx(original)
        ensure_command("/usr/sbin/nginx", "-t")
        ensure_command("systemctl", "reload", "nginx.service")
        raise
    return {**outcome(control, True, before, after, "구문 검사와 reload 후 선택한 설정을 검증했습니다."), **plan}


def wait_postgres(mode):
    if postgres_query(read_command, "SELECT pg_reload_conf()") != ["t"]:
        raise ValueError("PostgreSQL 설정 reload에 실패했습니다.")
    for _ in range(10):
        if postgres_query(read_command, "SHOW password_encryption") == [mode]:
            return
        time.sleep(0.25)
    raise ValueError("PostgreSQL 설정 reload 후 기본값을 검증하지 못했습니다.")


def postgres_change(apply):
    control = "D-08"
    mode, weak = postgres_passwords(read_command)
    before = ("pass" if mode == "scram-sha-256" and not weak else "fail", f"기본값 {mode} · SCRAM이 아닌 비밀번호 {weak}개")
    if mode == "scram-sha-256":
        message = "기존 계정의 비밀번호를 승인된 절차로 재발급하세요." if weak else "SCRAM 설정 기준을 충족합니다."
        return outcome(control, False, before, before, message)
    if not apply:
        return outcome(control, False, before, None, "신규 비밀번호의 기본값을 SCRAM-SHA-256으로 변경할 수 있습니다.")
    if postgres_query(read_command, "SELECT pg_is_in_recovery()") != ["f"]:
        raise ValueError("대기 모드 클러스터에서는 설정을 자동 변경하지 않습니다.")
    prior = postgres_query(
        read_command,
        "SELECT setting FROM pg_file_settings WHERE name = 'password_encryption' "
        "AND sourcefile = current_setting('data_directory') || '/postgresql.auto.conf'",
    )
    if prior not in ([], ["md5"], ["scram-sha-256"]):
        raise ValueError("클러스터의 기존 password_encryption 설정을 확인하세요.")
    postgres_query(read_command, "ALTER SYSTEM SET password_encryption TO 'scram-sha-256'")
    try:
        wait_postgres("scram-sha-256")
        after = postgres_observations(read_command)[control]
        if after[0] == "unknown":
            raise ValueError("변경 후 비밀번호 저장 방식 재확인에 실패했습니다.")
    except ValueError:
        restore = f"SET password_encryption TO '{prior[0]}'" if prior else "RESET password_encryption"
        postgres_query(read_command, f"ALTER SYSTEM {restore}")
        wait_postgres(mode)
        raise
    message = "기본값 적용 완료. 기존 비밀번호가 남으면 계정별 재발급이 필요합니다."
    return outcome(control, True, before, after, message)


def remediate(control, apply, expected_plan=None):
    if control in FILE_REMEDIATIONS:
        return change_metadata(control, apply)
    if control in NGINX_CONTROLS:
        return nginx_change(control, apply, expected_plan)
    if control == "D-08":
        return postgres_change(apply)
    raise ValueError(f"조치가 구현되지 않은 항목입니다: {control}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("control", choices=ACTIONABLE)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--expected-plan")
    args = parser.parse_args()
    if args.expected_plan is not None and (args.control != "WEB-16" or not args.apply):
        parser.error("--expected-plan requires WEB-16 --apply")
    try:
        if not supported_linux(os_release()):
            raise ValueError("조치 스크립트는 Ubuntu 24.04, Rocky Linux 9, Amazon Linux 2023용입니다.")
        if args.apply:
            lock = os.open("/run/lock/albatross-kisa.lock", os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                result = remediate(args.control, True, args.expected_plan)
            except BlockingIOError:
                raise ValueError("다른 설정 조치가 진행 중입니다.") from None
            finally:
                os.close(lock)
        else:
            result = remediate(args.control, False)
    except (ValueError, OSError) as exc:
        message = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError) else "대상 파일의 형식, 권한 또는 변경 복구 상태를 확인하세요."
        print(json.dumps({"control": args.control, "changed": False, "error": message}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
