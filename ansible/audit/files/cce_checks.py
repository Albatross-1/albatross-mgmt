"""Choose and execute configuration checks for a registered Unix host."""

import argparse
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

if __package__:
    from . import audit_node, kisa_controls
else:
    import audit_node
    import kisa_controls

CATALOG = kisa_controls.CATALOG

SERVICE_NAMES = {"nginx": "Nginx", "postgresql": "PostgreSQL"}
CONTROL_CODE = re.compile(r"(?:U|WEB|D)-[0-9]{2}")
SCRIPT_ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C.UTF-8"}
BASELINE_FILE = re.compile(r"[A-Za-z0-9_-]{1,64}")


def load_baseline():
    """mgmt가 넘긴 항목별 기준값(승인 목록·기관 정책)을 읽는다. 없거나 형식이 틀리면 빈 기준값이다."""
    try:
        data = json.loads(os.getenv("ALBATROSS_CCE_BASELINE") or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def script_arguments(code, baseline, scratch):
    """기준값의 "args"를 스크립트 인수로 넘긴다. "@이름"은 "files"의 내용을 쓴 임시 파일 경로로 바뀐다."""
    entry = baseline.get(code)
    if not isinstance(entry, dict):
        return []
    args, files = entry.get("args", []), entry.get("files", {})
    if not isinstance(args, list) or not isinstance(files, dict):
        raise ValueError
    result = []
    for arg in args:
        if not isinstance(arg, str):
            raise ValueError
        if not arg.startswith("@"):
            result.append(arg)
            continue
        name = arg[1:]
        if not BASELINE_FILE.fullmatch(name) or name not in files:
            raise ValueError
        content = files[name]
        path = Path(scratch, f"{code}-{name}")
        path.write_text(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False),
                        encoding="utf-8")
        result.append(str(path))
    return result


def installed_services():
    result = audit_node.read_command("systemctl", "list-unit-files", "--type=service", "--plain", "--no-legend", "--no-pager")
    if result is None or result.returncode:
        return None
    names = set()
    for line in result.stdout.splitlines():
        columns = line.split()
        if columns and columns[0] == "nginx.service":
            names.add("Nginx")
        if columns and kisa_controls.POSTGRESQL_UNIT.fullmatch(columns[0]):
            names.add("PostgreSQL")
    return names


def discover(scope, available=None):
    if scope not in {"auto", "linux", *SERVICE_NAMES}:
        raise ValueError("지원되는 점검 범위는 Unix, Web, DB입니다.")
    platform = audit_node.os_release()
    observed = audit_node.running_services()
    services = observed or []
    installed = installed_services() if scope != "linux" else set()
    names = {entry["name"] for entry in services} | (installed or set())
    issues = []
    scopes = []
    if scope in {"auto", "linux"}:
        scopes.append("linux")
    for family, label in SERVICE_NAMES.items():
        if scope not in {"auto", family}:
            continue
        if label in names:
            scopes.append(family)
        elif scope == family or installed is None:
            known_absent = installed is not None
            evidence = f"{label} systemd 유닛이 없습니다." if known_absent else "systemd 유닛 목록을 읽지 못했습니다."
            issues.append(audit_node.finding(f"{family}.service_discovery", label, "점검 대상 서비스 확인", "unknown",
                                             evidence, assessment="not_applicable" if known_absent else "error"))
    ready = set(available) if available is not None else {code for code, entry in CATALOG.items() if entry.get("built_in") or code in kisa_controls.UNIX_CONTROLS}
    codes = [code for code, entry in CATALOG.items() if code in ready and entry["scope"] in scopes and entry["method"] == "automatic"]
    configured = {CATALOG[code]["scope"] for code in codes}
    for family in scopes:
        if family not in configured:
            label = SERVICE_NAMES.get(family, platform["label"])
            issues.append(audit_node.finding(f"{family}.catalog", label, "점검 항목 준비 상태", "unknown",
                                             "고정된 커밋에 실행할 자동 점검 항목이 없습니다."))
    return {"audit_scope": scope, "platform": platform, "services": services,
            "scopes": [family for family in scopes if family in configured], "codes": codes, "issues": issues}


def script_result(result, code, returncode):
    status, evidence = result["status"], result["evidence"]
    if "code" in result and result["code"] != code:
        raise ValueError
    if not isinstance(evidence, str) or not evidence.strip():
        raise ValueError
    if "schema_version" not in result:
        if returncode != 0 or len(evidence) > 1024:
            raise ValueError
    else:
        allowed = ("pass", "fail", "unknown") if returncode == 2 else ("pass", "fail")
        if result.get("code") != code or status not in allowed:
            raise ValueError
        items = result.get("evidence_items", [])
        # Lead with incomplete or failed checks so they survive the evidence limit.
        for item in sorted((item for item in items if isinstance(item, dict)),
                           key=lambda item: item.get("result") == "pass"):
            source, observed = item.get("source"), item.get("observed")
            if isinstance(source, str) and isinstance(observed, str) and observed not in evidence:
                evidence += f" | {source}: {observed}"
            if len(evidence) >= 1024:
                break
        evidence = evidence[:1024]
        if returncode == 2:
            assessment = "not_applicable" if result.get("reason_code") == "not_applicable" else "manual"
            return "unknown", evidence, assessment
    if status == "not_applicable":
        return "unknown", evidence, "not_applicable"
    if status not in ("pass", "fail"):
        raise ValueError
    return status, evidence, "automatic"


ACCOUNT_NAME = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*[$]?")


def fix_candidates(code, result):
    accounts = {}
    for item in result.get("evidence_items", []):
        if not isinstance(item, dict) or item.get("result") != "fail":
            continue
        observed = item.get("observed")
        if not isinstance(observed, str):
            continue
        key = item.get("key")
        if code == "U-05" and key in {"passwd.extra_uid_zero", "nss.extra_uid_zero"}:
            groups = [("0", observed.partition(": ")[2])]
        elif code == "U-10" and key == "passwd.duplicate_uid":
            groups = re.findall(r"UID ([0-9]+): ([^/]+)", observed)
        else:
            continue
        for uid, names in groups:
            for name in map(str.strip, names.split(",")):
                if name != "root" and ACCOUNT_NAME.fullmatch(name):
                    accounts.setdefault(name, f"{name} · UID {uid}")
    return list(accounts.values())[:100]


def script_finding(code, scope, directory, platform, deadline, baseline=None):
    baseline = baseline or {}
    try:
        timeout = min(10, deadline - time.monotonic())
        if timeout <= 0:
            raise TimeoutError
        environment = {**SCRIPT_ENV, "ALBATROSS_OS_ID": platform["id"], "ALBATROSS_OS_VERSION": platform["version"],
                       "ALBATROSS_CCE_BASELINE": json.dumps(baseline, ensure_ascii=False)}
        with TemporaryDirectory(dir=directory) as scratch, TemporaryFile(dir=scratch) as output:
            environment["TMPDIR"] = scratch
            arguments = script_arguments(code, baseline, scratch)
            with subprocess.Popen(["/bin/bash", str(directory / f"{code}.sh"), *arguments], cwd=directory,
                                  env=environment, stdin=subprocess.DEVNULL, stdout=output,
                                  stderr=subprocess.DEVNULL, start_new_session=True) as proc:
                try:
                    returncode = proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    raise TimeoutError from None
            if returncode not in (0, 1, 2):
                raise ValueError
            output.seek(0)
            result = json.loads(output.read(1024 * 1024 + 1))
            status, evidence, assessment = script_result(result, code, returncode)
    except TimeoutError:
        return kisa_controls.describe(code, scope, "unknown", "점검 스크립트의 실행 시간이 초과되었습니다.", "error")
    except (OSError, TypeError, ValueError, KeyError):
        return kisa_controls.describe(code, scope, "unknown", "점검 스크립트의 종료 코드 또는 JSON 결과를 확인하세요.", "error")
    candidates = fix_candidates(code, result) if status == "fail" else []
    result = kisa_controls.describe(code, scope, status, evidence, assessment)
    if candidates:
        result["fix_candidates"] = candidates
    if code == "linux.auditd.service" and status == "fail" and result["guide"].get("fix_revision"):
        result["remedy"] = "enable_auditd"
    return result


def scan(plan, directory):
    platform = plan["platform"]
    services = plan["services"]
    active = {entry["name"] for entry in services}
    results = list(plan["issues"])
    baseline = load_baseline()
    deadline = time.monotonic() + 100
    for family in plan["scopes"]:
        label = SERVICE_NAMES.get(family, platform["label"])
        selected = [code for code in plan["codes"] if CATALOG[code]["scope"] == family]
        pinned_unix = family == "linux" and "revision" in kisa_controls.FIX_INDEX
        scripts = {
            code for code in selected
            if (pinned_unix or code not in kisa_controls.UNIX_CONTROLS)
            and (CONTROL_CODE.fullmatch(code) or code == "linux.auditd.service")
            and (directory / f"{code}.sh").is_file()
        }
        built_in = set(selected) - scripts - {"linux.auditd.service"}
        if built_in:
            results.extend(kisa_controls.controls_for(family, label, platform, family == "linux" or label in active,
                                                       audit_node.read_command, audit_node.nginx_finding, codes=built_in))
        results.extend(script_finding(code, label, directory, platform, deadline, baseline)
                       for code in selected if code in scripts)
        if family == "linux":
            if "linux.auditd.service" in selected and "linux.auditd.service" not in scripts:
                results.append({**audit_node.auditd_finding(platform), "guide": kisa_controls.guide_for("linux.auditd.service")})
            datastream = os.getenv("ALBATROSS_SCAP_DATASTREAM")
            if datastream or kisa_controls.amazon_linux_2023(platform):
                results.extend(item for item in audit_node.scap_findings(platform, datastream, os.getenv("ALBATROSS_SCAP_PROFILE", ""))
                               if item["assessment"] != "manual")
    return {"audit_scope": plan["audit_scope"], "platform": platform, "services": services, "findings": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("discover", "scan"))
    args = parser.parse_args()
    if args.action == "discover":
        result = discover(os.getenv("ALBATROSS_AUDIT_SCOPE", "auto"), json.loads(os.getenv("ALBATROSS_CCE_CODES", "null")))
    else:
        result = scan(json.loads(os.environ["ALBATROSS_CCE_PLAN"]), Path(__file__).parent)
    print(json.dumps(result, ensure_ascii=False))
