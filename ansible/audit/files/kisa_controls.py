"""KISA 2026 settings observations for the enrolled project workloads."""

import json
import os
import subprocess
import re
import stat
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

CATALOG = {
    control["id"]: control
    for control in json.loads(Path(__file__).with_name("kisa_controls.json").read_text(encoding="utf-8"))
}

FILE_CONTROLS = {
    "U-16": (("/etc/passwd",), 0o644, {"root"}, False),
    "U-18": (("/etc/shadow",), 0o400, {"root"}, False),
    "U-19": (("/etc/hosts",), 0o644, {"root"}, False),
    "U-20": (("/etc/inetd.conf", "/etc/xinetd.conf"), 0o600, {"root"}, True),
    "U-21": (("/etc/syslog.conf", "/etc/rsyslog.conf"), 0o640, {"root", "bin", "sys"}, True),
    "U-22": (("/etc/services",), 0o644, {"root", "bin", "sys"}, False),
    "U-29": (("/etc/hosts.lpd",), 0o600, {"root"}, True),
}

NGINX_CONTROLS = {
    "WEB-04": "autoindex",
    "WEB-16": "server_tokens",
    "WEB-18": "dav_methods",
    "WEB-19": "ssi",
}


def load_fix_index(name):
    try:
        return json.loads(Path(__file__).with_name(name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"controls": {}}


FIX_INDEX = load_fix_index("cce_unix_fixes.json")
WEB_FIX_INDEX = load_fix_index("cce_web_fixes.json")
DBMS_FIX_INDEX = load_fix_index("cce_dbms_fixes.json")

NGINX_MAIN = Path("/etc/nginx/nginx.conf")
POSTGRESQL_UNIT = re.compile(r"(?:postgresql(?:-[0-9]+|@[\w.-]*)?|patroni(?:@[\w.-]*)?)\.service")
PG_COMMAND = (
    "runuser", "-u", "postgres", "--", "env", "-i", "PATH=/usr/bin:/bin",
    "psql", "-XwqAt", "-h", "/var/run/postgresql", "-p", "5432",
    "-U", "postgres", "-d", "postgres", "-v", "ON_ERROR_STOP=1",
)


def amazon_linux_2023(platform):
    return platform.get("id") == "amzn" and platform.get("version") == "2023"


def rhel_family_linux(platform):
    return amazon_linux_2023(platform) or (
        platform.get("id") == "rocky" and platform.get("version", "").split(".")[0] == "9"
    )


def supported_linux(platform):
    version = platform.get("version", "").split(".")
    return rhel_family_linux(platform) or (platform.get("id") == "ubuntu" and version[:2] == ["24", "04"])


def describe(code, scope, status, evidence, assessment):
    entry = CATALOG[code]
    return {
        "code": code,
        "scope": scope,
        "title": entry["title"],
        "status": status,
        "assessment": assessment,
        "evidence": evidence[:1024],
        "guide": guide_for(code),
    }


def guide_for(code):
    entry = CATALOG[code]
    index = WEB_FIX_INDEX if code.startswith("WEB-") else DBMS_FIX_INDEX if code.startswith("D-") else FIX_INDEX
    fix = index["controls"].get(code)
    return {
        "edition": 2026 if entry.get("page") else None,
        "remediable": fix is not None,
        **({"fix_revision": index["revision"], "fix": fix} if fix is not None else {}),
        **{key: entry[key] for key in ("category", "check", "remediation", "method")},
        **{key: entry[key] for key in ("page", "severity", "script") if key in entry},
    }


def uid_allowed(uid, owners):
    if uid == 0:
        return True
    try:
        import pwd
        return pwd.getpwuid(uid).pw_name in owners - {"root"}
    except (ImportError, KeyError):
        return False


ACCOUNT_CONTROLS = ("U-04", "U-05", "U-10")
UNIX_CONTROLS = frozenset((*ACCOUNT_CONTROLS, *FILE_CONTROLS))
DROP_IN_DIRECTORIES = {"U-20": ("/etc/xinetd.d", "/etc/systemd"), "U-21": ("/etc/rsyslog.d",)}
U20_GUIDE = "KISA 2026 46~47쪽: (x)inetd.conf 및 xinetd.d·systemd 내 일반 파일은 root 소유, 0600 이하"


def file_paths(code):
    paths = list(FILE_CONTROLS[code][0])
    for name in DROP_IN_DIRECTORIES.get(code, ()):
        directory = Path(name)
        try:
            info = directory.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(info.st_mode):
            raise OSError(f"일반 디렉터리를 확인할 수 없습니다: {directory}")

        def on_error(error):
            raise error

        for root, directories, files in os.walk(directory, onerror=on_error, followlinks=False):
            directories.sort()
            for entry in sorted(files):
                path = Path(root, entry)
                if stat.S_ISREG(path.lstat().st_mode):
                    paths.append(str(path))
    return tuple(paths)


def journald_only():
    try:
        def active(unit):
            result = subprocess.run(["systemctl", "is-active", "--quiet", unit],
                                    capture_output=True, timeout=5)
            return result.returncode
        return active("systemd-journald.service") == 0 and all(
            active(unit) in {3, 4} for unit in
            ("syslog.service", "rsyslog.service", "syslog-ng.service", "sysklogd.service")
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


def file_metadata(code, inspect_paths=None):
    paths, limit, owners, optional = FILE_CONTROLS[code]
    items, uncertain, failed, present = [], False, False, 0
    if inspect_paths is None:
        try:
            inspect_paths = file_paths(code)
        except OSError as exc:
            return "unknown", f"점검 대상 경로를 읽지 못했습니다: {exc}"
    for path in inspect_paths:
        file = Path(path)
        try:
            info = file.lstat()
        except FileNotFoundError:
            failed |= not optional
            items.append(f"{file.name} 없음")
            continue
        except OSError:
            uncertain = True
            continue
        if not stat.S_ISREG(info.st_mode):
            uncertain = True
            items.append(f"{file.name} 일반 파일 확인 필요")
            continue
        present += 1
        mode = stat.S_IMODE(info.st_mode)
        failed |= not uid_allowed(info.st_uid, owners) or bool(mode & ~limit)
        items.append(f"{file.name} UID={info.st_uid}, {mode:04o}")
    if code == "U-20":
        items.insert(0, U20_GUIDE)
    if not present and not uncertain and code in {"U-20", "U-21"}:
        if code == "U-20" or journald_only():
            items.append("적용 대상 설정 파일이 없습니다." if code == "U-20" else "journald만 가동 중입니다.")
            return "not_applicable", " · ".join(items)
        uncertain = True
    status = "fail" if failed else "unknown" if uncertain else "pass"
    return status, " · ".join(items) or "파일 메타데이터를 읽지 못했습니다."


def local_accounts(passwd_path="/etc/passwd"):
    records = [line.split(":") for line in Path(passwd_path).read_text().splitlines() if line]
    if any(len(parts) != 7 or not parts[2].isdecimal() for parts in records) or not records:
        raise ValueError("Invalid passwd entries")
    return records


def account_observations(passwd_path="/etc/passwd", shadow_path="/etc/shadow"):
    try:
        records = local_accounts(passwd_path)
    except (OSError, ValueError):
        return {}
    uids = Counter(int(row[2]) for row in records)
    extra_roots = sum(int(row[2]) == 0 and row[0] != "root" for row in records)
    duplicate_uids = sum(count > 1 for count in uids.values())
    results = {
        "U-05": ("fail" if extra_roots else "pass", f"로컬 root 외 UID 0 계정 {extra_roots}개"),
        "U-10": ("fail" if duplicate_uids else "pass", f"로컬 중복 UID {duplicate_uids}개"),
    }
    try:
        shadow = {fields[0]: fields[1] for line in Path(shadow_path).read_text().splitlines()
                  if len(fields := line.split(":", 2)) == 3}
    except (OSError, UnicodeError):
        return results
    def locked(value):
        return value.startswith(("!", "*")) or value in {"NP", "UP"}

    def protected(row):
        if locked(row[1]):
            return True
        value = shadow.get(row[0], "")
        return row[1] == "x" and (locked(value) or bool(re.fullmatch(
            r"\$[0-9A-Za-z_-]+\$.+|[./0-9A-Za-z]{13}(?:[./0-9A-Za-z]{11})*", value
        )))

    unprotected = sum(not protected(row) for row in records)
    results["U-04"] = (
        "fail" if unprotected else "pass",
        f"shadow 참조 또는 잠금 확인이 필요한 로컬 계정 {unprotected}개",
    )
    return results


@dataclass(frozen=True)
class Directive:
    name: str
    args: tuple[str, ...]
    start: int
    end: int
    context: tuple[str, ...]
    block: bool


_TOKEN = re.compile(
    r'''\s+|\#[^\n]*|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|[;{}]|'''
    r'''(?:\\.|\$\{[a-zA-Z0-9_]+\}|[^\s;{}'"\\#])+'''
)
_CONFIG_FILE = re.compile(r"(?m)^# configuration file (/[^\n]+):\s*\n")
_DATA_BLOCKS = {"map", "geo", "types", "split_clients"}


def nginx_directives(content):
    context, parts, directives = [], [], []
    cursor = 0
    for match in _TOKEN.finditer(content):
        if match.start() != cursor:
            raise ValueError("Unsupported nginx configuration syntax")
        cursor = match.end()
        value = match[0]
        if not value.strip() or value.startswith("#"):
            continue
        if value == "}" and context and not parts:
            context.pop()
            continue
        if value in {";", "{"} and parts:
            values = tuple(item[0].strip("\"'") for item in parts)
            directives.append(Directive(values[0], values[1:], parts[0].start(), cursor, tuple(context), value == "{"))
            if value == "{":
                context.append(values[0])
            parts = []
        elif value in {";", "{", "}"}:
            raise ValueError("Unbalanced nginx directive")
        else:
            parts.append(match)
    if cursor != len(content) or context or parts:
        raise ValueError("Incomplete nginx configuration")
    return directives


def nginx_config_dump(command):
    unit = command("systemctl", "show", "--no-pager", "-p", "ExecStart", "--value", "nginx.service")
    if unit is None or unit.returncode or not unit.stdout.strip() or re.search(r"(?:^|\s)-[cp]", unit.stdout):
        raise ValueError("표준 nginx.service의 설정 경로를 확인하지 못했습니다.")
    proc = command("/usr/sbin/nginx", "-T", timeout=10)
    if proc is None or proc.returncode:
        raise ValueError("nginx -T로 설정을 읽지 못했습니다.")
    return proc.stdout


def nginx_configuration(command, *, dump=None):
    dump = nginx_config_dump(command) if dump is None else dump
    sections = list(_CONFIG_FILE.finditer(dump))
    if not sections or Path(sections[0][1]) != NGINX_MAIN:
        raise ValueError("표준 Nginx 주 설정 파일을 확인하지 못했습니다.")
    files = {}
    for index, section in enumerate(sections):
        end = sections[index + 1].start() if index + 1 < len(sections) else len(dump)
        files[Path(section[1])] = nginx_directives(dump[section.end():end])
    if not any(d.name == "http" and d.block and not d.context for d in files[NGINX_MAIN]):
        raise ValueError("Nginx HTTP 구성을 확인하지 못했습니다.")

    result = {}

    def expand(path, inherited=(), parents=()):
        if path in parents:
            raise ValueError("Nginx 포함 파일의 경로를 확인하지 못했습니다.")
        active = result.setdefault(path, [])
        for item in files[path]:
            context = inherited + item.context
            if _DATA_BLOCKS.intersection(context):
                continue
            active.append(replace(item, context=context))
            if item.name == "include" and len(item.args) == 1 and not item.block:
                pattern = NGINX_MAIN.parent / item.args[0]
                included = [candidate for candidate in files if candidate.match(str(pattern))]
                if not included and not any(char in str(pattern) for char in "*?["):
                    raise ValueError("nginx -T에서 포함 파일을 확인하지 못했습니다.")
                for candidate in included:
                    expand(candidate, context, (*parents, path))

    expand(NGINX_MAIN)
    return result


def nginx_settings(configuration, directive):
    for path, directives in configuration.items():
        for item in directives:
            if item.name == directive and not item.block and not _DATA_BLOCKS.intersection(item.context):
                yield path, item


def web_observations(command, response, *, configuration=None):
    try:
        if configuration is None:
            configuration = nginx_configuration(command)
    except ValueError as exc:
        return {code: ("unknown", str(exc)) for code in NGINX_CONTROLS}

    results = {}
    for code, directive in NGINX_CONTROLS.items():
        settings = list(nginx_settings(configuration, directive))
        enabled = sum(setting.args != ("off",) for _, setting in settings)
        if code == "WEB-18":
            enabled += sum(
                setting.args != ("off",) for _, setting in nginx_settings(configuration, "dav_ext_methods")
            )
        if enabled:
            results[code] = ("fail", f"활성 설정 {directive} 및 관련 옵션 {enabled}건")
        elif code == "WEB-16":
            live = response()
            global_off = any(setting.context == ("http",) for _, setting in settings)
            status = live["status"] if global_off or live["status"] == "fail" else "unknown"
            evidence = live["evidence"]
            if not global_off:
                evidence += " http 범위의 server_tokens off 및 가상 호스트를 확인하세요."
            results[code] = (status, evidence)
        else:
            results[code] = ("pass", f"nginx -T에서 활성 {directive} 설정 0건")
    return results


def postgres_query(command, *statements):
    args = [arg for statement in statements for arg in ("-c", statement)]
    result = command(*PG_COMMAND, *args, timeout=10)
    if result is None or result.returncode:
        raise ValueError("PostgreSQL 기본 클러스터의 로컬 조회에 실패했습니다.")
    return result.stdout.strip().splitlines()


def postgres_passwords(command):
    units = command("systemctl", "list-units", "--state=active", "--plain", "--no-legend",
                    "postgresql*.service", "patroni*.service")
    if units is None or units.returncode:
        raise ValueError("PostgreSQL 가동 클러스터의 수를 확인할 수 없습니다.")
    clusters = [
        fields[0] for line in units.stdout.splitlines()
        if (fields := line.split()) and fields[0] != "postgresql.service" and POSTGRESQL_UNIT.fullmatch(fields[0])
    ]
    if len(clusters) > 1:
        raise ValueError("가동 PostgreSQL 클러스터가 여러 개입니다.")
    mode, weak = postgres_query(
        command,
        "SHOW password_encryption",
        "SELECT count(*) FROM pg_authid WHERE rolpassword IS NOT NULL "
        "AND rolpassword NOT LIKE 'SCRAM-SHA-256$%'",
    )
    if mode not in {"scram-sha-256", "md5"} or not weak.isdecimal():
        raise ValueError("PostgreSQL 암호 알고리즘 판정을 읽지 못했습니다.")
    return mode, int(weak)


def postgres_observations(command):
    try:
        mode, weak = postgres_passwords(command)
    except ValueError:
        return {"D-08": ("unknown", "로컬 기본 클러스터의 암호 방식과 저장 알고리즘을 확인하지 못했습니다.")}
    return {"D-08": (
        "pass" if mode == "scram-sha-256" and not weak else "fail",
        f"기본값 {mode} · SCRAM이 아닌 비밀번호 {weak}개 (로컬 소켓 5432)",
    )}


def controls_for(family, label, platform, service_available, command, nginx_response, *, codes=None):
    observed = {}
    unavailable = "설정과 운영 정책을 검토해 판정할 항목입니다."
    if not service_available:
        unavailable = "선택한 서비스의 가동 유닛을 확인하지 못했습니다."
    elif family != "linux" and not supported_linux(platform):
        unavailable = "자동 수집 대상 OS는 Ubuntu 24.04, Rocky Linux 9, Amazon Linux 2023입니다."
    elif family == "linux":
        observed = account_observations()
        observed.update((code, file_metadata(code)) for code in FILE_CONTROLS)
    elif family == "nginx":
        observed = web_observations(command, nginx_response)
    elif family == "postgresql":
        observed = postgres_observations(command)

    findings = []
    for code, entry in CATALOG.items():
        if entry["scope"] != family or not entry.get("page") or (codes is not None and code not in codes):
            continue
        status, evidence = observed.get(code, ("unknown", unavailable))
        if status == "not_applicable":
            status, assessment = "unknown", "not_applicable"
        elif status != "unknown":
            assessment = "automatic"
        elif entry["method"] == "manual" or not supported_linux(platform):
            assessment = "manual"
        else:
            assessment = "error"
            if service_available and code not in observed:
                evidence = "자동 판정에 필요한 설정 근거를 읽지 못했습니다."
        findings.append(describe(code, label, status, evidence, assessment))
    return findings
