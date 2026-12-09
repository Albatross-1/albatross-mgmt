#!/usr/bin/env python3
"""Run policy-aware CCE remediations and verify them with the same check scripts."""

import argparse
import datetime as dt
import json
import os
import pwd
import grp
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path


CODE_PATTERN = re.compile(r"(?:U|WEB|D)-[0-9]{2}\Z")
SCOPE_INFO = {
    "unix": {"prefix": "U-", "catalog_scope": "linux", "repository": "unix"},
    "web": {"prefix": "WEB-", "catalog_scope": "nginx", "repository": "web"},
    "dbms": {"prefix": "D-", "catalog_scope": "postgresql", "repository": "dbms"},
}
FILE_RULES = {
    "U-16": (("/etc/passwd",), 0o644),
    "U-18": (("/etc/shadow",), 0o400),
    "U-19": (("/etc/hosts",), 0o644),
    "U-20": (("/etc/inetd.conf", "/etc/xinetd.conf"), 0o600),
    "U-21": (("/etc/syslog.conf", "/etc/rsyslog.conf"), 0o640),
    "U-22": (("/etc/services",), 0o644),
    "U-29": (("/etc/hosts.lpd",), 0o600),
}
POLICY_ACTION_TYPES = {
    "file_permissions", "path_permissions", "managed_block", "sudoers_block",
    "systemd_service", "systemd_reload",
    "postgresql_setting", "postgresql_role_login", "linux_account_shell", "linux_group_members",
    "pwconv", "quarantine_file",
}
NGINX_DIRECTIVES = {
    "WEB-04": "autoindex",
    "WEB-16": "server_tokens",
    "WEB-18": "dav_methods",
    "WEB-19": "ssi",
}
TOKEN_PATTERN = re.compile(
    r"\s+|\#[^\n]*|'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|[;{}]|"
    r"(?:\\.|[^\s;{}'\"\\#])+"
)
CONFIG_SECTION = re.compile(r"(?m)^# configuration file (.+?):\s*\n")
BACKUP_ROOT = Path("/var/backups/albatross-cce")
BUILTIN_HANDLERS = {
    **{code: {"profile": "file_permissions", "required_inputs": [], "allowed_actions": []}
       for code in FILE_RULES},
    "U-30": {"profile": "login_umask", "required_inputs": [], "allowed_actions": []},
    "U-37": {"profile": "scheduler_permissions", "required_inputs": [], "allowed_actions": []},
    **{code: {"profile": "nginx_directive", "required_inputs": [], "allowed_actions": []}
       for code in NGINX_DIRECTIVES},
    "D-08": {"profile": "postgresql_scram", "required_inputs": [], "allowed_actions": []},
}


class RemediationError(Exception):
    pass


class ChangeSet:
    def __init__(self, code, dry_run):
        self.code = code
        self.dry_run = dry_run
        self._backups = []
        self._undo = []
        self.changed = False

    @property
    def has_changes(self):
        return self.changed or bool(self._backups) or bool(self._undo)

    def add_undo(self, label, action):
        self._undo.append((label, action))

    def backup(self, path):
        if self.dry_run:
            raise RemediationError("dry-run에서는 백업이나 변경을 만들 수 없습니다.")
        path = path.absolute()
        if path.is_symlink() or not path.is_file():
            raise RemediationError(f"일반 파일만 조치할 수 있습니다: {path}")
        metadata = os.stat(path, follow_symlinks=False)
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_dir = BACKUP_ROOT / stamp / self.code
        backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(BACKUP_ROOT, 0o700)
        os.chmod(backup_dir.parent, 0o700)
        os.chmod(backup_dir, 0o700)
        backup_path = backup_dir / f"{len(self._backups) + 1:02d}-{path.name}"
        shutil.copy2(path, backup_path, follow_symlinks=False)
        self._backups.append((path, backup_path, metadata.st_uid, metadata.st_gid))
        return backup_path

    @property
    def backups(self):
        return [str(saved) for _, saved, _, _ in self._backups]

    def rollback(self):
        errors = []
        for original, saved, uid, gid in reversed(self._backups):
            try:
                shutil.copy2(saved, original, follow_symlinks=False)
                os.chown(original, uid, gid, follow_symlinks=False)
                saved_mode = stat.S_IMODE(os.stat(saved, follow_symlinks=False).st_mode)
                os.chmod(original, saved_mode, follow_symlinks=False)
            except OSError as exc:
                errors.append(f"{original}: {exc}")
        for label, action in reversed(self._undo):
            try:
                action()
            except Exception as exc:
                errors.append(f"{label}: {exc}")
        if errors:
            raise RemediationError("복구에 실패했습니다: " + "; ".join(errors))
        self.changed = False
        self._backups.clear()
        self._undo.clear()


def load_json(path, label):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RemediationError(f"{label} JSON을 읽지 못했습니다: {exc}") from None


def load_catalog(path):
    raw = load_json(path, "CCE 항목 목록")
    rows = raw.get("controls", []) if isinstance(raw, dict) else raw
    if not isinstance(rows, list):
        raise RemediationError("CCE 항목 목록 형식이 올바르지 않습니다.")
    return {item["id"]: item for item in rows if isinstance(item, dict) and isinstance(item.get("id"), str)}


def load_requirements(path, catalog):
    raw = load_json(path, "코드별 조치 정의")
    rows = raw.get("controls") if isinstance(raw, dict) else None
    if not isinstance(rows, dict):
        raise RemediationError("코드별 조치 정의에 controls 객체가 없습니다.")
    controls = {code for code, item in catalog.items()
                if item.get("scope") in {"linux", "nginx", "postgresql"} and CODE_PATTERN.fullmatch(code)}
    configured = set(rows) | set(BUILTIN_HANDLERS)
    missing, extra = sorted(controls - configured), sorted(configured - controls)
    if missing or extra:
        raise RemediationError(f"코드별 조치 정의가 점검 목록과 다릅니다. 누락={missing}, 초과={extra}")
    result = dict(BUILTIN_HANDLERS)
    for code, row in rows.items():
        if not isinstance(row, dict) or not isinstance(row.get("profile"), str) or not row["profile"]:
            raise RemediationError(f"{code} 조치 정의 형식이 올바르지 않습니다.")
        if not isinstance(row.get("required_inputs"), list) or not isinstance(row.get("allowed_actions"), list):
            raise RemediationError(f"{code} 조치 정의에 required_inputs 또는 allowed_actions 목록이 없습니다.")
        if not all(isinstance(item, str) and item for item in row["required_inputs"]):
            raise RemediationError(f"{code} required_inputs는 비어 있지 않은 문자열 목록이어야 합니다.")
        if len(set(row["required_inputs"])) != len(row["required_inputs"]):
            raise RemediationError(f"{code} required_inputs에 중복 항목이 있습니다.")
        if not all(item in POLICY_ACTION_TYPES for item in row["allowed_actions"]):
            raise RemediationError(f"{code}에 지원하지 않는 정책 작업 형식이 있습니다.")
        if row.get("manual_only") and row["allowed_actions"]:
            raise RemediationError(f"{code}는 manual_only 항목이므로 허용 작업 목록을 비워야 합니다.")
        result[code] = row
    return result


def input_is_supplied(value):
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict, tuple, set)):
        return bool(value)
    return True


def parse_findings(value):
    rows = value.get("findings") if isinstance(value, dict) else value
    if not isinstance(rows, list) or not rows:
        raise RemediationError("실패 항목이 담긴 비어 있지 않은 findings 목록이 필요합니다.")
    unique = {}
    for row in rows:
        if not isinstance(row, dict):
            raise RemediationError("findings 각 항목은 scope, code, status 필드를 가진 객체여야 합니다.")
        scope, code = row.get("scope"), row.get("code") or row.get("id")
        status = str(row.get("status", "fail")).lower()
        if scope not in SCOPE_INFO or not isinstance(code, str) or not CODE_PATTERN.fullmatch(code):
            raise RemediationError(f"지원하지 않는 범위 또는 코드입니다: {scope!r} / {code!r}")
        expected = SCOPE_INFO[scope]["prefix"]
        if not code.startswith(expected):
            raise RemediationError(f"{code} 코드는 {scope} 범위와 맞지 않습니다.")
        if status != "fail":
            raise RemediationError(f"{code}는 현재 status=fail인 항목만 받을 수 있습니다.")
        unique[(scope, code)] = {"scope": scope, "code": code}
    return list(unique.values())


def run_check(check_file, code, timeout, baseline):
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C.UTF-8"}
    if baseline is not None:
        env["ALBATROSS_CCE_BASELINE"] = baseline
    try:
        proc = subprocess.run(
            ["/bin/bash", str(check_file)], universal_newlines=True, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=timeout, check=False, env=env,
        )
    except subprocess.TimeoutExpired:
        return {"status": "unknown", "evidence": f"점검 시간 초과({timeout}초)"}
    except OSError as exc:
        return {"status": "unknown", "evidence": f"점검을 실행하지 못했습니다: {exc}"}

    parsed = None
    for line in reversed(proc.stdout.splitlines()):
        try:
            candidate = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(candidate, dict):
            parsed = candidate
            break
    if not isinstance(parsed, dict) or parsed.get("code") != code:
        return {"status": "unknown", "evidence": "점검 결과 JSON이 없거나 항목 코드가 일치하지 않습니다."}
    if proc.returncode == 0 and str(parsed.get("status", "")).lower() == "pass":
        status = "pass"
    elif proc.returncode == 1 and str(parsed.get("status", "")).lower() == "fail":
        status = "fail"
    else:
        status = "unknown"
    return {
        "status": status,
        "evidence": str(parsed.get("evidence") or parsed.get("summary") or parsed.get("reason_code") or "")[:1024],
        "return_code": proc.returncode,
        "evidence_items": parsed.get("evidence_items") if isinstance(parsed.get("evidence_items"), list) else [],
    }


def public_check_result(result):
    return {key: result[key] for key in ("status", "evidence", "return_code") if key in result}


def require_root():
    if os.geteuid() != 0:
        raise RemediationError("대상 서버에서 root 권한으로 실행해야 합니다.")


def mode_for_file(code, changes):
    path_texts, target_mode = FILE_RULES[code]
    targets = []
    for path_text in path_texts:
        path = Path(path_text)
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise RemediationError(f"대상 파일을 읽지 못했습니다: {path}: {exc}") from None
        if not stat.S_ISREG(info.st_mode) or path.is_symlink():
            raise RemediationError(f"일반 파일이 아니거나 심볼릭 링크여서 조치를 중단했습니다: {path}")
        targets.append((path, info))
    if not targets:
        raise RemediationError("점검 대상 파일이 없어서 조치를 적용하지 않았습니다.")
    changes_needed = []
    for path, info in targets:
        try:
            current_user = __import__("pwd").getpwuid(info.st_uid).pw_name
        except KeyError:
            current_user = ""
        desired_mode = target_mode
        if current_user != "root" or stat.S_IMODE(info.st_mode) != desired_mode:
            changes_needed.append((path, info, desired_mode))
    if not changes_needed:
        paths = ", ".join(str(path) for path, _ in targets)
        return {"changed": False, "action": f"{paths}는 이미 root 소유, {target_mode:04o}입니다."}
    if changes.dry_run:
        paths = ", ".join(str(path) for path, _, _ in changes_needed)
        return {"changed": False, "action": f"{paths} 소유자를 root로, 기준 권한 {target_mode:04o}로 설정합니다."}
    try:
        for path, info, desired_mode in changes_needed:
            changes.backup(path)
            os.chown(path, 0, info.st_gid, follow_symlinks=False)
            os.chmod(path, desired_mode, follow_symlinks=False)
    except OSError as exc:
        if changes.has_changes:
            changes.rollback()
        raise RemediationError(f"파일 권한 조치가 실패해 원본을 복구했습니다: {exc}") from None
    changes.changed = True
    paths = ", ".join(str(path) for path, _, _ in changes_needed)
    return {"changed": True, "action": f"{paths} 소유자를 root로, 기준 권한 {target_mode:04o}로 설정했습니다."}


def u30_umask(changes):
    candidates = [Path("/etc/login.defs"), Path("/etc/profile")]
    profile_dir = Path("/etc/profile.d")
    if profile_dir.is_dir():
        candidates.extend(sorted(profile_dir.glob("*.sh")))
    edits = []
    for path in candidates:
        if not path.exists():
            continue
        if path.is_symlink() or not path.is_file():
            raise RemediationError(f"UMASK 설정 경로가 일반 파일이 아닙니다: {path}")
        try:
            lines = path.read_text(encoding="utf-8").splitlines(True)
        except (OSError, UnicodeError) as exc:
            raise RemediationError(f"UMASK 설정 파일을 읽지 못했습니다: {path}: {exc}") from None
        updated = []
        changed = False
        login_defs = path == Path("/etc/login.defs")
        for line in lines:
            active = line.split("#", 1)[0].strip()
            pattern = r"^(\s*UMASK\s+)([0-7]{1,4})(\s*)$" if login_defs else r"^(\s*umask\s+)([0-7]{1,4})(\s*;?\s*)$"
            match = re.match(pattern, active)
            if match and (int(match.group(2), 8) & 0o022) != 0o022:
                replacement = match.group(1) + "022" + match.group(3)
                comment_at = line.find("#")
                if comment_at >= 0:
                    replacement += line[comment_at:].rstrip("\r\n")
                if line.endswith("\r\n"):
                    replacement += "\r\n"
                elif line.endswith("\n"):
                    replacement += "\n"
                updated.append(replacement)
                changed = True
            else:
                updated.append(line)
        if changed:
            edits.append((path, "".join(updated)))
    if not edits:
        raise RemediationError("U-30 실패 근거와 일치하는 단순 숫자 UMASK 설정이 없습니다. 복합 설정은 직접 검토하세요.")
    if changes.dry_run:
        return {"changed": False, "action": "시스템 로그인 설정의 미준수 UMASK 값을 022로 맞춥니다."}
    try:
        for path, content in edits:
            atomic_write(path, content, changes)
        changes.changed = True
    except (OSError, RemediationError) as exc:
        if changes.has_changes:
            changes.rollback()
        raise RemediationError(f"UMASK 조치가 실패해 원본을 복구했습니다: {exc}") from None
    return {"changed": True, "action": "시스템 로그인 설정의 미준수 UMASK 값을 022로 맞췄습니다."}


def u37_scheduler_permissions(before, changes):
    failures = [item for item in before.get("evidence_items", [])
                if isinstance(item, dict) and item.get("key") == "scheduler.mode" and item.get("result") == "fail"]
    targets = {}
    for item in failures:
        source, expected = item.get("source"), item.get("expected", "")
        match = re.search(r"권한 ([0-7]{3,4}) 이하", expected)
        if not isinstance(source, str) or not Path(source).is_absolute() or not match:
            raise RemediationError("U-37 실패 근거에서 대상 파일과 허용 권한을 특정하지 못했습니다.")
        path = Path(os.path.normpath(source))
        allowed_files = {
            Path("/usr/bin/crontab"), Path("/usr/bin/at"), Path("/etc/crontab"),
            Path("/etc/cron.allow"), Path("/etc/cron.deny"), Path("/etc/at.allow"),
            Path("/etc/at.deny"),
        }
        allowed_directories = [Path("/etc/cron.d"), Path("/etc/cron.hourly"),
                               Path("/etc/cron.daily"), Path("/etc/cron.weekly"),
                               Path("/etc/cron.monthly"), Path("/var/spool/cron"),
                               Path("/var/spool/crontab"), Path("/var/spool/crontabs"),
                               Path("/var/spool/atjobs"), Path("/var/spool/at"),
                               Path("/var/spool/at/atjobs")]
        in_known_path = path in allowed_files
        for directory in allowed_directories:
            try:
                relative = path.relative_to(directory)
                in_known_path |= bool(relative.parts) and ".." not in relative.parts
            except ValueError:
                pass
        if not in_known_path:
            raise RemediationError(f"U-37 근거 경로가 예약 작업 허용 목록 밖입니다: {path}")
        if int(match.group(1), 8) not in {0o640, 0o750}:
            raise RemediationError(f"U-37 허용 권한 값이 예상 범위 밖입니다: {source}")
        if any(parent.is_symlink() for parent in (path, *path.parents) if parent.exists()):
            raise RemediationError(f"심볼릭 링크 경로는 직접 검토해야 합니다: {path}")
        if path.is_symlink() or not path.is_file():
            raise RemediationError(f"일반 파일이 아니거나 심볼릭 링크인 예약 작업 경로는 직접 검토해야 합니다: {path}")
        targets[path] = int(match.group(1), 8)
    if not targets:
        raise RemediationError("U-37 실패 파일 근거를 읽지 못했습니다.")
    if changes.dry_run:
        return {"changed": False, "action": f"예약 작업 관련 파일 {len(targets)}개의 소유자와 권한을 기준에 맞춥니다."}
    try:
        for path, maximum in targets.items():
            info = os.stat(path, follow_symlinks=False)
            changes.backup(path)
            os.chown(path, 0, info.st_gid, follow_symlinks=False)
            os.chmod(path, maximum, follow_symlinks=False)
        changes.changed = True
    except OSError as exc:
        if changes.has_changes:
            changes.rollback()
        raise RemediationError(f"U-37 파일 권한 조치가 실패해 원본을 복구했습니다: {exc}") from None
    return {"changed": True, "action": f"예약 작업 관련 파일 {len(targets)}개의 소유자와 권한을 기준에 맞췄습니다."}


def nginx_tokenize(content):
    context = []
    words = []
    result = []
    position = 0
    for match in TOKEN_PATTERN.finditer(content):
        if match.start() != position:
            raise RemediationError("Nginx 설정 구문을 안전하게 해석할 수 없습니다.")
        position = match.end()
        value = match.group(0)
        if not value.strip() or value.startswith("#"):
            continue
        if value == "}" and context and not words:
            context.pop()
            continue
        if value in {";", "{"} and words:
            name = words[0][0].strip("\"'")
            args = tuple(item[0].strip("\"'") for item in words[1:])
            result.append({"name": name, "args": args, "start": words[0][1], "end": match.end(),
                           "context": tuple(context), "block": value == "{"})
            if value == "{":
                context.append(name)
            words = []
        elif value in {";", "{", "}"}:
            raise RemediationError("Nginx 설정의 중괄호 또는 지시문이 맞지 않습니다.")
        else:
            words.append((value, match.start()))
    if position != len(content) or context or words:
        raise RemediationError("Nginx 설정을 끝까지 해석하지 못했습니다.")
    return result


def nginx_sections(dump):
    matches = list(CONFIG_SECTION.finditer(dump))
    if not matches or dump[:matches[0].start()].strip():
        raise RemediationError("nginx -T 출력에서 활성 설정 파일을 확인하지 못했습니다.")
    sections = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(dump)
        path = Path(match.group(1)).absolute()
        sections[path] = dump[match.end():end]
    return sections


def atomic_write(path, content, changes):
    info = os.stat(path, follow_symlinks=False)
    try:
        attributes = {name: os.getxattr(path, name, follow_symlinks=False)
                      for name in os.listxattr(path, follow_symlinks=False)}
    except OSError as exc:
        raise RemediationError(f"{path}의 ACL 또는 보안 속성을 읽지 못했습니다: {exc}") from None
    changes.backup(path)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.cce-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.chown(temporary, info.st_uid, info.st_gid)
        os.chmod(temporary, stat.S_IMODE(info.st_mode))
        for name, value in attributes.items():
            os.setxattr(temporary, name, value, follow_symlinks=False)
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def nginx_apply(code, changes):
    directive = NGINX_DIRECTIVES[code]
    try:
        dump_proc = subprocess.run(["/usr/sbin/nginx", "-T"], universal_newlines=True, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RemediationError(f"Nginx 활성 설정을 읽지 못했습니다: {exc}") from None
    if dump_proc.returncode:
        raise RemediationError("nginx -T가 실패했습니다. 설정을 바꾸지 않았습니다.")
    sections = nginx_sections(dump_proc.stdout)
    main = Path("/etc/nginx/nginx.conf").absolute()
    if main not in sections:
        raise RemediationError("표준 /etc/nginx/nginx.conf가 활성 설정에 없습니다.")

    edits = {}
    occurrences = 0
    http_open = None
    for path, content in sections.items():
        directives = nginx_tokenize(content)
        if path == main:
            blocks = [item for item in directives if item["name"] == "http" and item["block"] and not item["context"]]
            if len(blocks) != 1:
                raise RemediationError("기본 설정의 http 블록을 하나로 특정하지 못했습니다.")
            http_open = blocks[0]["end"]
        for item in directives:
            if item["name"] != directive:
                continue
            occurrences += 1
            if item["args"] == ("off",):
                continue
            line_start = content.rfind("\n", 0, item["start"]) + 1
            indent = content[line_start:item["start"]]
            if indent.strip():
                indent = ""
            edits.setdefault(path, []).append((item["start"], item["end"], f"{indent}{directive} off;"))

    has_http_default = any(item["name"] == directive and item["context"] == ("http",)
                           for path, content in sections.items() for item in nginx_tokenize(content))
    if occurrences == 0 or (code == "WEB-16" and not has_http_default):
        if http_open is None:
            raise RemediationError("기본 설정의 http 블록을 찾지 못했습니다.")
        edits.setdefault(main, []).append((http_open, http_open, f"\n    {directive} off;"))

    if not edits:
        return {"changed": False, "action": f"활성 Nginx 설정의 {directive} 지시문은 이미 off입니다."}
    if changes.dry_run:
        return {"changed": False, "action": f"활성 Nginx 설정에서 {directive} 값을 off로 맞추고 nginx -t 후 재점검합니다."}

    written = []
    try:
        for path, replacements in edits.items():
            if path.is_symlink() or not path.is_file():
                raise RemediationError(f"일반 설정 파일만 바꿀 수 있습니다: {path}")
            original = sections[path]
            updated = original
            for start, end, value in sorted(replacements, reverse=True):
                updated = updated[:start] + value + updated[end:]
            atomic_write(path, updated, changes)
            written.append(path)
        check = subprocess.run(["/usr/sbin/nginx", "-t"], universal_newlines=True, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=15, check=False)
        if check.returncode:
            raise RemediationError("nginx -t가 실패했습니다. 변경 파일을 복구합니다.")
        reload_result = subprocess.run(["systemctl", "reload", "nginx.service"], universal_newlines=True,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20, check=False)
        if reload_result.returncode:
            raise RemediationError("Nginx reload가 실패했습니다. 변경 파일을 복구합니다.")
    except Exception:
        changes.rollback()
        subprocess.run(["systemctl", "reload", "nginx.service"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=20, check=False)
        raise
    changes.changed = True
    return {"changed": True, "action": f"활성 Nginx 설정의 {directive} 지시문을 off로 적용했습니다."}


def pg_query(sql, timeout=8):
    command = ["runuser", "-u", "postgres", "--", "env", "-i", "PATH=/usr/bin:/bin",
               "PGCONNECT_TIMEOUT=2", "PGOPTIONS=-c statement_timeout=5000 -c search_path=pg_catalog",
               "psql", "-XwqAt", "-h", "/var/run/postgresql", "-p", "5432", "-U", "postgres",
               "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-c", sql]
    try:
        result = subprocess.run(command, universal_newlines=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RemediationError(f"PostgreSQL 쿼리를 실행하지 못했습니다: {exc}") from None
    if result.returncode:
        raise RemediationError("PostgreSQL 상태를 읽거나 변경하지 못했습니다.")
    return result.stdout.strip()


def sql_literal(value):
    return "'" + value.replace("'", "''") + "'"


def sql_identifier(value):
    if not isinstance(value, str) or not value or "\x00" in value or len(value.encode("utf-8")) > 63:
        raise RemediationError("PostgreSQL 역할 이름이 올바르지 않습니다.")
    return '"' + value.replace('"', '""') + '"'


def action_description(action):
    kind = action.get("type")
    labels = {
        "file_permissions": "지정 파일의 소유자와 권한 조정",
        "path_permissions": "지정 파일 또는 디렉터리의 소유자와 권한 조정",
        "managed_block": "지정 설정 파일의 관리 블록 적용",
        "sudoers_block": "sudo 설정의 관리 블록 적용 및 visudo 검사",
        "systemd_service": "지정 systemd 서비스의 상태와 부팅 설정 조정",
        "systemd_reload": "지정 systemd 서비스 설정 다시 읽기",
        "postgresql_setting": "지정 PostgreSQL 설정값 조정",
        "postgresql_role_login": "승인된 PostgreSQL 역할의 로그인 권한 제한",
        "linux_account_shell": "승인된 Unix 계정의 로그인 셸 제한",
        "linux_group_members": "승인된 Unix 그룹 구성원 설정",
        "pwconv": "로컬 비밀번호 정보를 shadow 파일로 이동",
        "quarantine_file": "지정 파일을 복구 가능한 격리 경로로 이동",
    }
    return labels.get(kind, "지원하지 않는 정책 조치")


def validate_action(action):
    if not isinstance(action, dict):
        raise RemediationError("각 정책 조치는 객체여야 합니다.")
    kind = action.get("type")
    if kind == "file_permissions":
        path = action.get("path")
        if not isinstance(path, str) or not Path(path).is_absolute() or ".." in Path(path).parts:
            raise RemediationError("file_permissions.path는 절대 경로여야 합니다.")
        mode = action.get("mode")
        if not isinstance(mode, str) or not re.fullmatch(r"(?:[0-7]{3}|0[0-7]{3})", mode):
            raise RemediationError("file_permissions.mode는 3~4자리 8진수 문자열이어야 합니다.")
        for key in ("owner", "group"):
            if key in action and (not isinstance(action[key], str) or not action[key]):
                raise RemediationError(f"file_permissions.{key}는 비어 있지 않은 이름이어야 합니다.")
    elif kind == "path_permissions":
        path = action.get("path")
        if not isinstance(path, str) or not Path(path).is_absolute() or ".." in Path(path).parts:
            raise RemediationError("path_permissions.path는 절대 경로여야 합니다.")
        mode = action.get("mode")
        if not isinstance(mode, str) or not re.fullmatch(r"(?:[0-7]{3}|0[0-7]{3})", mode):
            raise RemediationError("path_permissions.mode는 3~4자리 8진수 문자열이어야 합니다.")
        for key in ("owner", "group"):
            if key in action and (not isinstance(action[key], str) or not action[key]):
                raise RemediationError(f"path_permissions.{key}는 비어 있지 않은 이름이어야 합니다.")
    elif kind == "managed_block":
        path, begin, end, content = (action.get(key) for key in ("path", "begin", "end", "content"))
        if not isinstance(path, str) or not Path(path).is_absolute() or ".." in Path(path).parts:
            raise RemediationError("managed_block.path는 절대 경로여야 합니다.")
        if not all(isinstance(item, str) and item for item in (begin, end, content)) or begin == end:
            raise RemediationError("managed_block에는 begin, end, content 문자열이 필요합니다.")
        if "\n" in begin or "\n" in end:
            raise RemediationError("managed_block의 begin/end 표식은 한 줄이어야 합니다.")
    elif kind == "sudoers_block":
        path, begin, end, content = (action.get(key) for key in ("path", "begin", "end", "content"))
        target = Path(path) if isinstance(path, str) else Path(".")
        if (not target.is_absolute() or ".." in target.parts or
                not (target == Path("/etc/sudoers") or target.parent == Path("/etc/sudoers.d"))):
            raise RemediationError("sudoers_block.path는 /etc/sudoers 또는 /etc/sudoers.d의 파일이어야 합니다.")
        if not all(isinstance(item, str) and item for item in (begin, end, content)) or begin == end:
            raise RemediationError("sudoers_block에는 begin, end, content 문자열이 필요합니다.")
        if "\n" in begin or "\n" in end:
            raise RemediationError("sudoers_block의 begin/end 표식은 한 줄이어야 합니다.")
    elif kind == "systemd_service":
        if not isinstance(action.get("unit"), str) or not re.fullmatch(r"[A-Za-z0-9_.@:-]+\.(?:service|socket)", action["unit"]):
            raise RemediationError("systemd_service.unit은 정확한 .service 또는 .socket 유닛이어야 합니다.")
        if action.get("state") not in {"started", "stopped"} or not isinstance(action.get("enabled"), bool):
            raise RemediationError("systemd_service는 state=started|stopped와 enabled=true|false가 필요합니다.")
    elif kind == "systemd_reload":
        if not isinstance(action.get("unit"), str) or not re.fullmatch(r"[A-Za-z0-9_.@:-]+\.service", action["unit"]):
            raise RemediationError("systemd_reload.unit은 정확한 .service 유닛이어야 합니다.")
    elif kind == "postgresql_setting":
        name, value = action.get("name"), action.get("value")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_.]*", name):
            raise RemediationError("postgresql_setting.name 형식이 올바르지 않습니다.")
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.,:/ +%-]{1,200}", value):
            raise RemediationError("postgresql_setting.value에 허용되지 않는 문자가 있습니다.")
    elif kind == "postgresql_role_login":
        roles = action.get("roles")
        if action.get("state") != "no_login" or not isinstance(roles, list) or not roles or not all(isinstance(item, str) and item for item in roles):
            raise RemediationError("postgresql_role_login은 roles 목록과 state=no_login이 필요합니다.")
        if "postgres" in roles:
            raise RemediationError("postgres 관리 역할의 접속은 이 조치로 제한하지 않습니다. 별도 접근 경로를 설계해야 합니다.")
        for role in roles:
            sql_identifier(role)
    elif kind == "linux_account_shell":
        users, shell = action.get("users"), action.get("shell")
        if not isinstance(users, list) or not users or not all(isinstance(item, str) and item for item in users):
            raise RemediationError("linux_account_shell.users 문자열 목록이 필요합니다.")
        if shell not in {"/usr/sbin/nologin", "/sbin/nologin", "/bin/false"}:
            raise RemediationError("linux_account_shell.shell은 nologin 또는 false 경로여야 합니다.")
        if not Path(shell).is_file():
            raise RemediationError(f"지정 셸이 없습니다: {shell}")
    elif kind == "linux_group_members":
        group, members = action.get("group"), action.get("members")
        if not isinstance(group, str) or not group:
            raise RemediationError("linux_group_members.group가 필요합니다.")
        if not isinstance(members, list) or not members or not all(isinstance(item, str) and item for item in members):
            raise RemediationError("linux_group_members.members는 비어 있지 않은 사용자명 목록이어야 합니다.")
        if len(set(members)) != len(members):
            raise RemediationError("linux_group_members.members에 중복 계정이 있습니다.")
    elif kind == "pwconv":
        if action.keys() - {"type"}:
            raise RemediationError("pwconv는 type 외 입력을 받지 않습니다.")
    elif kind == "quarantine_file":
        path = action.get("path")
        if not isinstance(path, str) or not Path(path).is_absolute() or ".." in Path(path).parts:
            raise RemediationError("quarantine_file.path는 절대 경로여야 합니다.")
    else:
        raise RemediationError(f"지원하지 않는 정책 조치입니다: {kind!r}")


def policy_path(path_text):
    path = Path(path_text)
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise RemediationError(f"정책 대상은 존재하는 일반 파일이어야 합니다: {path}")
    return path


def execute_policy_action(action, changes, dry_run):
    validate_action(action)
    kind = action["type"]
    if kind == "file_permissions":
        path = policy_path(action["path"])
        info = os.stat(path, follow_symlinks=False)
        target_uid = pwd.getpwnam(action["owner"]).pw_uid if action.get("owner") else info.st_uid
        target_gid = grp.getgrnam(action["group"]).gr_gid if action.get("group") else info.st_gid
        target_mode = int(action["mode"], 8)
        if (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (target_uid, target_gid, target_mode):
            return {"changed": False, "action": f"{path}가 정책값과 일치합니다."}
        if dry_run:
            return {"changed": False, "action": f"{path}에 지정한 소유자·그룹·권한을 적용합니다."}
        changes.backup(path)
        os.chown(path, target_uid, target_gid, follow_symlinks=False)
        os.chmod(path, target_mode, follow_symlinks=False)
        changes.changed = True
        return {"changed": True, "action": f"{path}에 지정한 소유자·그룹·권한을 적용했습니다."}

    if kind == "path_permissions":
        path = Path(action["path"])
        if path.is_symlink() or not path.exists():
            raise RemediationError(f"정책 대상은 존재하는 심볼릭 링크가 아닌 경로여야 합니다: {path}")
        info = os.stat(path, follow_symlinks=False)
        if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
            raise RemediationError(f"정책 대상은 일반 파일 또는 디렉터리여야 합니다: {path}")
        target_uid = pwd.getpwnam(action["owner"]).pw_uid if action.get("owner") else info.st_uid
        target_gid = grp.getgrnam(action["group"]).gr_gid if action.get("group") else info.st_gid
        target_mode = int(action["mode"], 8)
        if (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (target_uid, target_gid, target_mode):
            return {"changed": False, "action": f"{path}가 정책값과 일치합니다."}
        if dry_run:
            return {"changed": False, "action": f"{path}에 지정한 소유자·그룹·권한을 적용합니다."}
        try:
            attrs = {name: os.getxattr(path, name, follow_symlinks=False)
                     for name in os.listxattr(path, follow_symlinks=False)}
        except OSError as exc:
            raise RemediationError(f"{path}의 ACL 또는 보안 속성을 읽지 못했습니다: {exc}") from None
        def restore_path_metadata():
            os.chown(path, info.st_uid, info.st_gid, follow_symlinks=False)
            os.chmod(path, stat.S_IMODE(info.st_mode), follow_symlinks=False)
            for name, value in attrs.items():
                os.setxattr(path, name, value, follow_symlinks=False)
        changes.add_undo(str(path), restore_path_metadata)
        changes.changed = True
        os.chown(path, target_uid, target_gid, follow_symlinks=False)
        os.chmod(path, target_mode, follow_symlinks=False)
        return {"changed": True, "action": f"{path}에 지정한 소유자·그룹·권한을 적용했습니다."}

    if kind in {"managed_block", "sudoers_block"}:
        path = policy_path(action["path"])
        if kind == "sudoers_block" and path != Path("/etc/sudoers"):
            if path.parent.resolve() != Path("/etc/sudoers.d"):
                raise RemediationError("sudoers_block 대상이 /etc/sudoers.d 디렉터리 밖을 가리킵니다.")
        content = path.read_text(encoding="utf-8")
        begin, end, body = action["begin"], action["end"], action["content"].rstrip("\n")
        if content.count(begin) != content.count(end) or content.count(begin) > 1:
            raise RemediationError(f"{path}의 관리 표식이 없거나 중복되어 있습니다.")
        block = f"{begin}\n{body}\n{end}"
        if begin in content:
            start = content.index(begin)
            finish = content.index(end, start) + len(end)
            updated = content[:start] + block + content[finish:]
        else:
            updated = content.rstrip("\n") + ("\n\n" if content.strip() else "") + block + "\n"
        if updated == content:
            return {"changed": False, "action": f"{path}의 관리 블록이 정책값과 일치합니다."}
        if dry_run:
            suffix = " 적용 뒤 visudo 문법 검사를 합니다." if kind == "sudoers_block" else ""
            return {"changed": False, "action": f"{path}의 관리 블록을 지정 내용으로 맞춥니다.{suffix}"}
        atomic_write(path, updated, changes)
        changes.changed = True
        if kind == "sudoers_block":
            check = subprocess.run(["/usr/sbin/visudo", "-c", "-f", str(path)],
                                   universal_newlines=True, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, timeout=15, check=False)
            if check.returncode:
                raise RemediationError("visudo 문법 검사가 실패했습니다. sudo 설정 변경을 복구합니다.")
        return {"changed": True, "action": f"{path}의 관리 블록을 지정 내용으로 적용했습니다."}

    if kind == "systemd_service":
        unit = action["unit"]
        active_proc = subprocess.run(["systemctl", "show", "-p", "ActiveState", "--value", unit],
                                     universal_newlines=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=8, check=False)
        enabled_proc = subprocess.run(["systemctl", "is-enabled", unit], universal_newlines=True,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=8, check=False)
        enable_state = enabled_proc.stdout.strip()
        if active_proc.returncode or active_proc.stdout.strip() == "not-found" or enable_state in {"masked", "not-found"}:
            raise RemediationError(f"{unit} 상태를 안전하게 읽지 못했습니다.")
        previous_active = active_proc.stdout.strip() == "active"
        previous_enabled = enable_state in {"enabled", "enabled-runtime"}
        target_active = action["state"] == "started"
        if previous_active == target_active and previous_enabled == action["enabled"]:
            return {"changed": False, "action": f"{unit} 상태가 정책값과 일치합니다."}
        if dry_run:
            return {"changed": False, "action": f"{unit}를 {action['state']}, enabled={str(action['enabled']).lower()}로 설정합니다."}
        def restore_service():
            if enable_state == "enabled-runtime":
                enable_command = ["systemctl", "enable", "--runtime", unit]
            elif enable_state == "enabled":
                enable_command = ["systemctl", "enable", unit]
            elif enable_state == "disabled":
                enable_command = ["systemctl", "disable", unit]
            else:
                enable_command = None
            if enable_command:
                subprocess.run(enable_command, check=True, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, timeout=12)
            subprocess.run(["systemctl", "start" if previous_active else "stop", unit], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=12)
        changes.add_undo(unit, restore_service)
        commands = []
        if action["enabled"]:
            commands.append(["systemctl", "enable", unit])
        elif previous_enabled:
            commands.append(["systemctl", "disable", unit])
        commands.append(["systemctl", "start" if target_active else "stop", unit])
        for command in commands:
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE, timeout=12)
        changes.changed = True
        return {"changed": True, "action": f"{unit}를 {action['state']}, enabled={str(action['enabled']).lower()}로 설정했습니다."}

    if kind == "systemd_reload":
        unit = action["unit"]
        if dry_run:
            return {"changed": False, "action": f"{unit}에 reload를 요청합니다."}
        changes.add_undo(unit + " reload", lambda: subprocess.run(
            ["systemctl", "reload", unit], check=True, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, timeout=15))
        subprocess.run(["systemctl", "reload", unit], check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE, timeout=15)
        changes.changed = True
        return {"changed": True, "action": f"{unit}에 reload를 요청했습니다."}

    if kind == "postgresql_setting":
        name, value = action["name"], action["value"]
        previous = pg_query("SELECT current_setting(" + sql_literal(name) + ", true)")
        if not previous:
            raise RemediationError(f"PostgreSQL 설정을 찾지 못했습니다: {name}")
        if previous == value:
            return {"changed": False, "action": f"PostgreSQL {name}이 정책값과 일치합니다."}
        if dry_run:
            return {"changed": False, "action": f"PostgreSQL {name}을 정책값으로 설정하고 reload합니다."}
        def restore_setting():
            pg_query(f"ALTER SYSTEM SET {name} = {sql_literal(previous)}")
            pg_query("SELECT pg_reload_conf()")
        changes.add_undo(name, restore_setting)
        changes.changed = True
        pg_query(f"ALTER SYSTEM SET {name} = {sql_literal(value)}")
        pg_query("SELECT pg_reload_conf()")
        return {"changed": True, "action": f"PostgreSQL {name}을 정책값으로 설정하고 reload했습니다."}

    if kind == "postgresql_role_login":
        roles = action["roles"]
        previous = {}
        for role in roles:
            row = pg_query("SELECT rolcanlogin::text FROM pg_roles WHERE rolname = " + sql_literal(role))
            if row not in {"true", "false"}:
                raise RemediationError(f"PostgreSQL 역할을 하나로 확인할 수 없습니다: {role}")
            previous[role] = row == "true"
        to_lock = [role for role in roles if previous[role]]
        if not to_lock:
            return {"changed": False, "action": "지정한 PostgreSQL 역할은 이미 NOLOGIN입니다."}
        if dry_run:
            return {"changed": False, "action": f"지정한 PostgreSQL 역할 {len(to_lock)}개의 로그인을 제한합니다."}
        def restore_roles():
            for role, can_login in previous.items():
                pg_query(f"ALTER ROLE {sql_identifier(role)} {'LOGIN' if can_login else 'NOLOGIN'}")
        changes.add_undo("PostgreSQL 역할 로그인", restore_roles)
        changes.changed = True
        for role in to_lock:
            pg_query(f"ALTER ROLE {sql_identifier(role)} NOLOGIN")
        return {"changed": True, "action": f"지정한 PostgreSQL 역할 {len(to_lock)}개의 로그인을 제한했습니다."}

    if kind == "linux_account_shell":
        users, shell = action["users"], action["shell"]
        previous = {}
        for username in users:
            try:
                account = pwd.getpwnam(username)
            except KeyError:
                raise RemediationError(f"Unix 계정을 찾지 못했습니다: {username}") from None
            if account.pw_uid == 0:
                raise RemediationError("UID 0 계정의 셸은 이 조치로 바꾸지 않습니다.")
            previous[username] = account.pw_shell
        changes_needed = [name for name in users if previous[name] != shell]
        if not changes_needed:
            return {"changed": False, "action": "지정한 Unix 계정 셸이 정책값과 일치합니다."}
        if dry_run:
            return {"changed": False, "action": f"지정한 Unix 계정 {len(changes_needed)}개의 셸을 제한합니다."}
        def restore_shells():
            for username, old_shell in previous.items():
                subprocess.run(["/usr/sbin/usermod", "--shell", old_shell or "/bin/sh", username],
                               check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=12)
        changes.add_undo("Unix 계정 셸", restore_shells)
        changes.changed = True
        for username in changes_needed:
            subprocess.run(["/usr/sbin/usermod", "--shell", shell, username], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=12)
        return {"changed": True, "action": f"지정한 Unix 계정 {len(changes_needed)}개의 셸을 제한했습니다."}

    if kind == "linux_group_members":
        group_name, members = action["group"], action["members"]
        try:
            group = grp.getgrnam(group_name)
        except KeyError:
            raise RemediationError(f"Unix 그룹을 찾지 못했습니다: {group_name}") from None
        for username in members:
            try:
                pwd.getpwnam(username)
            except KeyError:
                raise RemediationError(f"그룹에 넣을 Unix 계정을 찾지 못했습니다: {username}") from None
        previous = sorted(group.gr_mem)
        desired = sorted(members)
        if previous == desired:
            return {"changed": False, "action": f"{group_name} 그룹 구성원이 정책값과 일치합니다."}
        if dry_run:
            return {"changed": False, "action": f"{group_name} 그룹 구성원을 승인 목록에 맞춥니다."}
        def set_members(values):
            subprocess.run(["gpasswd", "--members", ",".join(values), group_name], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=12)
        changes.add_undo(group_name, lambda: set_members(previous))
        changes.changed = True
        set_members(desired)
        return {"changed": True, "action": f"{group_name} 그룹 구성원을 승인 목록에 맞췄습니다."}

    if kind == "pwconv":
        paths = [Path("/etc/passwd"), Path("/etc/shadow"), Path("/etc/passwd-"), Path("/etc/shadow-")]
        present = set()
        for path in paths:
            if path.is_symlink():
                raise RemediationError(f"심볼릭 링크인 계정 파일은 직접 검토해야 합니다: {path}")
            if path.exists():
                if not path.is_file():
                    raise RemediationError(f"계정 경로가 일반 파일이 아닙니다: {path}")
                present.add(path)
        if dry_run:
            return {"changed": False, "action": "pwconv로 로컬 계정의 비밀번호 정보를 shadow 파일에 정리합니다."}
        for path in present:
            changes.backup(path)
        created = [path for path in paths if path not in present]
        def remove_new_files():
            for path in created:
                if path.exists():
                    path.unlink()
        changes.add_undo("pwconv 신규 계정 파일", remove_new_files)
        changes.changed = True
        subprocess.run(["pwconv"], check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE, timeout=30)
        return {"changed": True, "action": "pwconv로 로컬 계정의 비밀번호 정보를 shadow 파일에 정리했습니다."}

    if kind == "quarantine_file":
        path = Path(action["path"])
        if path.is_symlink() or not path.is_file():
            raise RemediationError(f"격리 대상은 존재하는 일반 파일이어야 합니다: {path}")
        if dry_run:
            return {"changed": False, "action": f"{path}를 복구 가능한 격리 경로로 이동합니다."}
        quarantine = path.parent / ".albatross-cce-quarantine" / dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        quarantine.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(quarantine.parent, 0o700)
        os.chmod(quarantine.parent.parent, 0o700)
        os.chmod(quarantine, 0o700)
        destination = quarantine / f"{path.name}.{len(changes._undo) + 1}"
        if destination.exists():
            raise RemediationError(f"격리 경로가 이미 있습니다: {destination}")
        def restore_quarantined():
            if path.exists():
                raise RemediationError(f"복구 위치에 같은 이름의 파일이 생겼습니다: {path}")
            destination.rename(path)
        path.rename(destination)
        changes.add_undo(str(path), restore_quarantined)
        changes.changed = True
        return {"changed": True, "action": f"{path}를 {destination}로 옮겼습니다."}

    raise RemediationError(f"지원하지 않는 정책 조치입니다: {kind}")


def run_policy_actions(code, policy, changes, requirement):
    controls = policy.get("controls", {}) if isinstance(policy, dict) else {}
    entry = controls.get(code, {}) if isinstance(controls, dict) else {}
    if requirement.get("manual_only"):
        return {"changed": False, "manual_required": True,
                "action": "이 항목은 계정·서비스·데이터 의존성을 먼저 검토해야 하므로 자동 변경하지 않습니다."}
    required_inputs = requirement.get("required_inputs", [])
    inputs = entry.get("inputs") if isinstance(entry, dict) else None
    inputs = inputs if isinstance(inputs, dict) else {}
    missing_inputs = [name for name in required_inputs
                      if name not in inputs or not input_is_supplied(inputs[name])]
    if missing_inputs:
        return {"changed": False, "needs_policy": True, "missing_inputs": missing_inputs,
                "action": "서버별 필수 기준값을 모두 입력해야 조치할 수 있습니다."}
    actions = entry.get("actions") if isinstance(entry, dict) else None
    if not isinstance(actions, list) or not actions:
        return {"changed": False, "needs_policy": True,
                "action": "이 항목에는 서버별 조치값이 필요합니다. policy.controls[코드].actions에 승인된 작업을 지정하세요."}
    allowed_actions = set(requirement.get("allowed_actions", []))
    for action in actions:
        validate_action(action)
        if action["type"] not in allowed_actions:
            raise RemediationError(f"{code}에서 허용하지 않는 정책 조치입니다: {action['type']}")
    if changes.dry_run:
        return {"changed": False, "action": "계획: " + " / ".join(action_description(item) for item in actions)}
    outcomes = []
    for action in actions:
        outcomes.append(execute_policy_action(action, changes, dry_run=False))
    return {"changed": changes.changed, "action": " / ".join(item["action"] for item in outcomes)}


def pg_d08_apply(changes):
    state = pg_query("SELECT current_setting('password_encryption') || '|' || "
                     "count(*) FILTER (WHERE rolpassword IS NOT NULL AND "
                     "rolpassword NOT LIKE 'SCRAM-SHA-256$%')::text FROM pg_authid")
    mode, separator, weak_count = state.partition("|")
    if not separator or not weak_count.isdecimal():
        raise RemediationError("현재 암호화 방식과 저장된 비밀번호 유형을 해석하지 못했습니다.")
    if int(weak_count):
        raise RemediationError(
            f"SCRAM 이외 비밀번호 {weak_count}개가 남아 있습니다. 계정별 비밀번호 재발급과 앱 접속 검증이 필요합니다."
        )
    if mode == "scram-sha-256":
        return {"changed": False, "action": "기본 암호화 방식이 이미 SCRAM-SHA-256입니다."}
    if changes.dry_run:
        return {"changed": False, "action": "PostgreSQL password_encryption을 scram-sha-256으로 설정하고 reload합니다."}
    def restore_password_encryption():
        pg_query("ALTER SYSTEM SET password_encryption = " + sql_literal(mode))
        pg_query("SELECT pg_reload_conf()")
    changes.add_undo("PostgreSQL password_encryption", restore_password_encryption)
    changes.changed = True
    pg_query("ALTER SYSTEM SET password_encryption = 'scram-sha-256'")
    pg_query("SELECT pg_reload_conf()")
    return {"changed": True, "action": "PostgreSQL password_encryption을 SCRAM-SHA-256으로 설정하고 reload했습니다."}


def remediation_for(code, scope, policy, changes, before, requirement):
    if code in FILE_RULES:
        return mode_for_file(code, changes)
    if code == "U-30":
        return u30_umask(changes)
    if code == "U-37":
        return u37_scheduler_permissions(before, changes)
    if code in NGINX_DIRECTIVES:
        return nginx_apply(code, changes)
    if code == "D-08":
        return pg_d08_apply(changes)
    catalog_item = policy.get("controls", {}).get(code, {}) if isinstance(policy, dict) else {}
    operator_note = catalog_item.get("operator_note") if isinstance(catalog_item, dict) else None
    action = run_policy_actions(code, policy, changes, requirement)
    if operator_note:
        action["operator_note"] = operator_note
    return action


def check_path(check_repos, scope, code):
    root = check_repos.get(scope)
    if not isinstance(root, str) or not root:
        raise RemediationError(f"{scope} CCE 저장소 경로가 지정되지 않았습니다.")
    root_path = Path(root).resolve()
    candidate = root_path / "check" / f"{code}.sh"
    try:
        candidate.resolve().relative_to(root_path)
    except ValueError:
        raise RemediationError(f"점검 스크립트 경로가 저장소 밖을 가리킵니다: {candidate}") from None
    if not candidate.is_file():
        raise RemediationError(f"고정 저장소에 {code} 점검 스크립트가 없습니다: {candidate}")
    return candidate


def process_one(finding, check_repos, catalog, requirements, policy, apply, timeout):
    scope, code = finding["scope"], finding["code"]
    entry = catalog.get(code, {})
    requirement = requirements.get(code)
    if requirement is None:
        raise RemediationError(f"{code}는 코드별 조치 정의에 없습니다.")
    expected_scope = SCOPE_INFO[scope]["catalog_scope"]
    if entry and entry.get("scope") != expected_scope:
        raise RemediationError(f"{code} 범위가 고정 항목 목록과 맞지 않습니다.")
    check_file = check_path(check_repos, scope, code)
    section = policy.get("baseline", {}) if isinstance(policy, dict) else {}
    baseline = json.dumps(section, ensure_ascii=False, separators=(",", ":")) if section else None
    before = run_check(check_file, code, timeout, baseline)
    result = {"scope": scope, "code": code, "title": entry.get("title", code),
              "before": public_check_result(before),
              "changed": False, "backups": [], "remediation_guide": entry.get("remediation", ""),
              "profile": requirement.get("profile"),
              "required_inputs": requirement.get("required_inputs", []),
              "allowed_actions": requirement.get("allowed_actions", []),
              "manual_only": bool(requirement.get("manual_only"))}
    if before["status"] == "pass":
        result.update(status="already_compliant", action="현재 점검에서 양호로 확인되어 건너뛰었습니다.")
        return result
    if before["status"] != "fail":
        result.update(status="check_unknown", action="현재 점검 결과가 불명확해 변경하지 않았습니다.")
        return result

    changes = ChangeSet(code, dry_run=not apply)
    try:
        action = remediation_for(code, scope, policy, changes, before, requirement)
    except (RemediationError, OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
        saved = changes.backups
        if apply and changes.has_changes:
            try:
                changes.rollback()
                result.update(status="needs_review_rolled_back", action=str(exc), backups=saved)
            except RemediationError as rollback_error:
                result.update(status="rollback_failed", action=str(exc), rollback_error=str(rollback_error), backups=saved)
        else:
            result.update(status="needs_review", action=str(exc), backups=saved)
        return result
    result.update(action=action.get("action", ""), needs_policy=bool(action.get("needs_policy")),
                  manual_required=bool(action.get("manual_required")),
                  missing_inputs=action.get("missing_inputs", []),
                  policy_note=action.get("operator_note"))
    if action.get("operator_note"):
        result["operator_note"] = str(action["operator_note"])[:1024]
    if not apply:
        if action.get("manual_required"):
            result["status"] = "manual_required"
        else:
            result["status"] = "needs_policy" if action.get("needs_policy") else "planned"
        return result
    if action.get("manual_required"):
        result["status"] = "manual_required"
        return result
    if action.get("needs_policy"):
        result["status"] = "needs_policy"
        return result

    result["changed"] = changes.changed
    result["backups"] = changes.backups
    after = run_check(check_file, code, timeout, baseline)
    result["after"] = public_check_result(after)
    if after["status"] == "pass":
        result["status"] = "compliant"
    elif changes.has_changes:
        saved = changes.backups
        try:
            changes.rollback()
            if code in NGINX_DIRECTIVES:
                subprocess.run(["systemctl", "reload", "nginx.service"], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=20, check=False)
            result["changed"] = False
            result["backups"] = saved
            result["status"] = "not_compliant_rolled_back"
            result["action"] += " 재점검이 양호가 아니어서 변경을 복구했습니다."
        except (RemediationError, OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
            result["status"] = "rollback_failed"
            result["rollback_error"] = str(exc)
            result["backups"] = saved
    else:
        result["status"] = "not_compliant"
    return result


def main():
    parser = argparse.ArgumentParser(description="여러 CCE 실패 항목을 조치하고 같은 점검 스크립트로 재검증합니다.")
    parser.add_argument("--findings", type=Path, help="status=fail인 항목 목록 JSON")
    parser.add_argument("--check-repos", type=Path, help="unix/web/dbms 저장소 경로 JSON")
    parser.add_argument("--catalog", type=Path, default=Path(__file__).with_name("kisa_controls.json"))
    parser.add_argument("--requirements", type=Path,
                        default=Path(__file__).with_name("cce_remediation_requirements.json"),
                        help="코드별 입력값과 허용 조치 정의 JSON")
    parser.add_argument("--policy", type=Path, help="서버별 CCE 기준값 JSON")
    parser.add_argument("--list-controls", action="store_true", help="전체 Unix·Nginx·PostgreSQL 항목과 처리 방식을 출력합니다.")
    parser.add_argument("--policy-template", action="store_true", help="전체 항목의 서버별 정책 입력 틀을 JSON으로 출력합니다.")
    parser.add_argument("--apply", action="store_true", help="실제 조치를 적용합니다. 생략하면 계획만 출력합니다.")
    parser.add_argument("--timeout", type=int, default=60, help="항목별 점검 제한 시간(초, 기본 60)")
    args = parser.parse_args()

    try:
        catalog = load_catalog(args.catalog)
        requirements = load_requirements(args.requirements, catalog)
        if args.list_controls:
            rows = []
            for code, item in catalog.items():
                scope = {"linux": "unix", "nginx": "web", "postgresql": "dbms"}.get(item.get("scope"))
                if scope is None or not CODE_PATTERN.fullmatch(code):
                    continue
                requirement = requirements[code]
                rows.append({"scope": scope, "code": code, "title": item.get("title", code),
                             "profile": requirement["profile"],
                             "required_inputs": requirement["required_inputs"],
                             "allowed_actions": requirement["allowed_actions"],
                             "manual_only": bool(requirement.get("manual_only")),
                             "remediation_guide": item.get("remediation", "")})
            print(json.dumps({"schema_version": 1, "total": len(rows), "controls": rows},
                             ensure_ascii=False, indent=2))
            return 0
        if args.policy_template:
            controls = {}
            for code, item in catalog.items():
                scope = item.get("scope")
                if scope not in {"linux", "nginx", "postgresql"} or not CODE_PATTERN.fullmatch(code):
                    continue
                requirement = requirements[code]
                controls[code] = {
                    "title": item.get("title", code),
                    "profile": requirement["profile"],
                    "required_inputs": requirement["required_inputs"],
                    "allowed_actions": requirement["allowed_actions"],
                    "manual_only": bool(requirement.get("manual_only")),
                    "inputs": {name: "" for name in requirement["required_inputs"]},
                    "operator_note": "",
                    "actions": [],
                }
            template = {"cce_remediation_policy": {
                "version": 1, "baseline": {}, "controls": controls,
            }}
            print(json.dumps(template, ensure_ascii=False, indent=2))
            return 0
        if args.findings is None or args.check_repos is None:
            raise RemediationError("조치를 실행할 때 --findings와 --check-repos가 필요합니다.")
        findings_raw = load_json(args.findings, "실패 항목")
        findings = parse_findings(findings_raw)
        check_repos = load_json(args.check_repos, "CCE 저장소 경로")
        if not isinstance(check_repos, dict):
            raise RemediationError("CCE 저장소 경로는 unix, web, dbms 키가 있는 객체여야 합니다.")
        policy = load_json(args.policy, "조치 정책") if args.policy else {}
        if not isinstance(policy, dict):
            raise RemediationError("조치 정책 JSON은 객체여야 합니다.")
        if isinstance(policy.get("cce_remediation_policy"), dict):
            policy = policy["cce_remediation_policy"]
        if args.timeout < 1 or args.timeout > 3600:
            raise RemediationError("--timeout 값은 1~3600 사이여야 합니다.")
        if args.apply:
            require_root()
        outcomes = []
        for finding in findings:
            try:
                outcomes.append(process_one(finding, check_repos, catalog, requirements,
                                            policy, args.apply, args.timeout))
            except RemediationError as exc:
                outcomes.append({"scope": finding["scope"], "code": finding["code"],
                                 "status": "error", "action": str(exc)})
        report = {
            "schema_version": 1,
            "mode": "apply" if args.apply else "dry_run",
            "results": outcomes,
            "summary": {
                "total": len(outcomes),
                "compliant": sum(row.get("status") in {"compliant", "already_compliant"} for row in outcomes),
                "needs_policy": sum(row.get("status") == "needs_policy" for row in outcomes),
                "manual_required": sum(row.get("status") == "manual_required" for row in outcomes),
                "failed": sum(row.get("status") not in {
                    "compliant", "already_compliant", "planned", "needs_policy", "manual_required"
                } for row in outcomes),
            },
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if (report["summary"]["failed"] == 0 and report["summary"]["needs_policy"] == 0
                     and report["summary"]["manual_required"] == 0) else 1
    except RemediationError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
