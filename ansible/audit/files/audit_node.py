"""Collect narrowly scoped configuration evidence on an enrolled Linux node."""

import http.client
import json
import os
import re
import shlex
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

if __package__:
    from .kisa_controls import amazon_linux_2023, controls_for, guide_for, supported_linux
else:
    from kisa_controls import amazon_linux_2023, controls_for, guide_for, supported_linux

SCAP_AUDIT_CHECKS = (
    ("xccdf_org.ssgproject.content_rule_package_audit_installed", "OpenSCAP", "감사 패키지 설치"),
    ("xccdf_org.ssgproject.content_rule_service_auditd_enabled", "OpenSCAP", "감사 서비스 활성화"),
)
NGINX = ("nginx.response.version", "Nginx", "HTTP 응답의 Nginx 버전 노출 제한")
FASTAPI = ("fastapi.service.reload", "FastAPI", "서비스 실행 인자에서 자동 재로드 비활성화")


def read_command(*args, timeout=5):
    try:
        return subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None


def properties(unit, *keys):
    result = read_command("systemctl", "show", "--no-pager", *[f"--property={key}" for key in keys], unit)
    if result is None:
        return {}
    data = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    return data if result.returncode == 0 or data.get("LoadState") == "not-found" else {}


def os_release():
    values = {}
    for line in Path("/etc/os-release").read_text().splitlines():
        key, separator, value = line.partition("=")
        if separator and key in {"ID", "VERSION_ID", "PRETTY_NAME"}:
            parts = shlex.split(value)
            values[key] = " ".join(parts)
    return {"id": values.get("ID", ""), "version": values.get("VERSION_ID", ""), "label": values.get("PRETTY_NAME", "Linux")}


def finding(code, scope, title, status, evidence, *, remedy=None, assessment=None):
    return {
        "code": code, "scope": scope, "title": title, "status": status, "evidence": evidence,
        "remedy": remedy, "assessment": assessment or ("error" if status == "unknown" else "automatic"),
    }


def auditd_finding(platform):
    unit = properties("auditd.service", "LoadState", "UnitFileState", "ActiveState")
    scope = platform["label"]
    check = ("linux.auditd.service", scope, "감사 서비스 활성화")
    load_state = unit.get("LoadState")
    if not load_state:
        return finding(*check, "unknown", "systemd에서 감사 서비스 상태를 읽지 못했습니다.")

    healthy = load_state == "loaded" and unit.get("UnitFileState") == "enabled" and unit.get("ActiveState") == "active"
    supported = supported_linux(platform)
    repairable = load_state in {"loaded", "not-found"} and not healthy and supported
    evidence = ", ".join(f"{key}={value}" for key, value in unit.items())
    return finding(*check, "pass" if healthy else "fail", evidence, remedy="enable_auditd" if repairable else None)


def running_services():
    units = read_command("systemctl", "list-units", "--type=service", "--state=active", "--plain", "--no-legend", "--no-pager")
    if units is None or units.returncode:
        return None
    active = [line.split()[0] for line in units.stdout.splitlines() if line.strip()]
    services = []
    names = {"nginx.service": "Nginx", "fastapi.service": "FastAPI", "auditd.service": "Auditd"}
    for unit in active:
        if unit in names:
            services.append({"name": names[unit], "unit": unit})
        elif re.fullmatch(r"postgresql(?:-[0-9]+|@[A-Za-z0-9_.-]+)?\.service", unit):
            services.append({"name": "PostgreSQL", "unit": unit})
    return services


def nginx_finding():
    check = NGINX
    connection = http.client.HTTPConnection("127.0.0.1", 80, timeout=3)
    try:
        connection.request("HEAD", "/")
        header = connection.getresponse().getheader("Server", "").lower()
    except (OSError, http.client.HTTPException):
        return finding(*check, "unknown", "로컬 HTTP 80 응답을 확인할 수 없습니다.")
    finally:
        connection.close()
    if header.startswith("nginx/"):
        return finding(*check, "fail", "로컬 HTTP 응답 Server 헤더에 Nginx 버전이 포함되어 있습니다.")
    if header == "nginx":
        return finding(*check, "pass", "로컬 HTTP 응답 Server 헤더는 nginx입니다.")
    return finding(*check, "unknown", "로컬 HTTP 응답의 Nginx 헤더를 식별하지 못했습니다.")


def fastapi_finding():
    check = FASTAPI
    start = properties("fastapi.service", "ExecStart").get("ExecStart")
    if not start:
        return finding(*check, "unknown", "systemd에서 FastAPI 실행 인자를 읽지 못했습니다.")
    if not re.search(r"[/ =](?:uvicorn|fastapi)(?=[ ;}]|$)", start):
        return finding(*check, "unknown", "FastAPI 실행 스크립트에서 재로드 인자를 확인하세요.", assessment="manual")
    if re.search(r"(?<!\S)--reload(?=[ =;}]|$)", start):
        return finding(*check, "fail", "systemd ExecStart에 --reload가 있습니다.")
    return finding(*check, "pass", "systemd ExecStart에 --reload가 없습니다.")


def scap_rule_observation(data, check):
    rule_id, _, _ = check
    rule = data.find(f".//{{*}}rule-result[@idref='{rule_id}']")
    result = rule.findtext("{*}result") if rule is not None else None
    status = result if result in {"pass", "fail"} else "unknown"
    assessment = {"notapplicable": "not_applicable", "notchecked": "manual", "informational": "manual"}.get(result)
    observation = finding(*check, status, f"XCCDF 판정 {result or '미확인'}", assessment=assessment)
    source_rule = data.find(f".//{{*}}Rule[@id='{rule_id}']")
    if source_rule is not None:
        for ident in source_rule.findall("{*}ident"):
            if re.fullmatch(r"CCE-[0-9]+-[0-9]", ident.text or ""):
                observation["cce"] = ident.text
                break
    return observation


def scap_findings(platform, datastream, profile):
    if amazon_linux_2023(platform):
        return [finding("linux.scap", platform["label"], "OpenSCAP 적용 여부", "unknown",
                        "Amazon Linux 2023에는 이 배포의 OpenSCAP 데이터스트림을 적용하지 않습니다.",
                        assessment="not_applicable")]

    def unavailable(reason):
        return [finding(*check, "unknown", reason) for check in SCAP_AUDIT_CHECKS]

    version = platform["version"].split(".")
    expected = {
        ("rocky", ("9",)): "ssg-rl9-ds.xml",
        ("ubuntu", ("24", "04")): "ssg-ubuntu2404-ds.xml",
    }
    key = (platform["id"], tuple(version[:1] if platform["id"] == "rocky" else version[:2]))
    if expected.get(key) != Path(datastream).name or not profile:
        return unavailable("대상 OS와 SCAP 데이터스트림을 확인하세요.")

    with TemporaryDirectory(prefix="albatross-xccdf-") as scratch:
        results = Path(scratch) / "result.xml"
        arguments = ["oscap", "xccdf", "eval", "--profile", profile]
        for rule_id, _, _ in SCAP_AUDIT_CHECKS:
            arguments.extend(("--rule", rule_id))
        proc = read_command(*arguments, "--results", str(results), datastream, timeout=75)
        if proc is None or proc.returncode not in {0, 2}:
            return unavailable("OpenSCAP 실행 결과를 읽지 못했습니다.")
        try:
            data = ElementTree.parse(results).getroot()
        except (OSError, ElementTree.ParseError):
            return unavailable("XCCDF 결과 파일을 읽지 못했습니다.")
        return [scap_rule_observation(data, check) for check in SCAP_AUDIT_CHECKS]


def collect(scope="auto"):
    platform = os_release()
    observed = running_services()
    services = observed or []
    names = {item["name"] for item in services}
    findings = []
    if scope in {"auto", "linux"}:
        findings.extend(controls_for("linux", platform["label"], platform, True, read_command, nginx_finding))
        findings.append({**auditd_finding(platform), "guide": guide_for("linux.auditd.service")})
        datastream = os.getenv("ALBATROSS_SCAP_DATASTREAM")
        if datastream or amazon_linux_2023(platform):
            findings.extend(scap_findings(platform, datastream, os.getenv("ALBATROSS_SCAP_PROFILE", "")))
    for family, label in (("nginx", "Nginx"), ("postgresql", "PostgreSQL")):
        if scope == family or (scope == "auto" and label in names):
            findings.extend(controls_for(family, label, platform, label in names, read_command, nginx_finding))
    if scope == "fastapi" or (scope == "auto" and "FastAPI" in names):
        result = fastapi_finding() if "FastAPI" in names else finding(
            *FASTAPI, "unknown", "선택한 서비스의 가동 유닛을 확인하지 못했습니다.",
        )
        findings.append({**result, "guide": guide_for(FASTAPI[0])})
    if scope == "auto" and observed is None:
        findings.append(finding("linux.service_discovery", platform["label"], "실행 중인 서비스 확인", "unknown", "systemd에서 실행 중인 서비스 유닛을 읽지 못했습니다."))
    return {"audit_scope": scope, "platform": platform, "services": services, "findings": findings}


if __name__ == "__main__":
    print(json.dumps(collect(os.getenv("ALBATROSS_AUDIT_SCOPE", "auto")), ensure_ascii=False))
