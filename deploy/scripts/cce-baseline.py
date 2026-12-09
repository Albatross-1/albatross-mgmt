#!/usr/bin/env python3
"""CCE 점검 기준값(ALBATROSS_CCE_BASELINE) 파일을 만든다.

팀이 정한 정책 파일(cce-baseline.policy.json)에 Terraform 출력에서 얻은 인프라 값을 합친다.

    terraform -chdir=terraform/target-v2-ubuntu output -json > /tmp/tf.json
    python3 deploy/scripts/cce-baseline.py --terraform /tmp/tf.json \
        --policy deploy/cce-baseline.policy.json --output ops/inventory/cce-baseline.json

ops/inventory/cce-baseline.json에 두면 워커가 /etc/albatross/cce-baseline.json(MGMT_CCE_BASELINE_FILE)으로 읽어 점검마다 대상 서버로 전달한다.

Terraform에서 채우는 값
- D-10.allowed_cidrs      database_recovery.db_app_networks, etcd·모니터링 서버 사설 IP(/32)
- WEB-10.allowed_upstreams target_architecture.api_upstream (내부 API ALB 주소:포트)
- WEB-20, WEB-21          alb.protocol (HTTPS면 ALB가 TLS를 종료하고 평문 HTTP 리스너가 없음)
"""

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit


def output(outputs, name):
    entry = outputs.get(name)
    return entry.get("value") if isinstance(entry, dict) else None


def add_list(baseline, code, key, values):
    values = [value for value in values if value]
    if not values:
        return
    section = baseline.setdefault(code, {})
    merged = list(section.get(key) or [])
    merged += [value for value in values if value not in merged]
    section[key] = merged


def from_terraform(baseline, outputs):
    recovery = output(outputs, "database_recovery") or {}
    target = output(outputs, "target_architecture") or {}
    networks = list(recovery.get("db_app_networks") or [])
    hosts = list((target.get("etcd_members") or {}).values())
    hosts += [node.get("ip") for node in (target.get("monitoring") or {}).values() if isinstance(node, dict)]
    add_list(baseline, "D-10", "allowed_cidrs", networks + [f"{host}/32" for host in hosts if host])

    upstream = target.get("api_upstream")
    if upstream:
        parts = urlsplit(upstream)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        add_list(baseline, "WEB-10", "allowed_upstreams", [f"{parts.hostname}:{port}"])

    alb = output(outputs, "alb") or {}
    protocol = str(alb.get("protocol") or "").upper()
    if protocol:
        https = protocol == "HTTPS"
        sources = {"WEB-20": f"Terraform alb.protocol={protocol}",
                   "WEB-21": f"Terraform alb.protocol={protocol}" + (", 평문 HTTP 리스너 없음" if https else "")}
        for code, key in (("WEB-20", "alb_https_listener"), ("WEB-21", "alb_http_redirect")):
            section = baseline.setdefault(code, {})
            if section.get("tls_termination", "alb") == "alb":
                section.update(tls_termination="alb", source=sources[code])
                section.setdefault(key, https)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--policy", type=Path, required=True, help="팀 정책 기준값 JSON")
    parser.add_argument("--terraform", type=Path, help="terraform output -json 결과 파일")
    parser.add_argument("--output", type=Path, help="결과 파일 (생략하면 표준 출력)")
    args = parser.parse_args()

    baseline = json.loads(args.policy.read_text(encoding="utf-8"))
    if not isinstance(baseline, dict):
        sys.exit("정책 파일은 항목 코드별 JSON 객체여야 합니다.")
    # "_"로 시작하는 키는 설명용이라 결과에 넣지 않는다.
    baseline = {code: value for code, value in baseline.items() if not code.startswith("_")}
    for value in baseline.values():
        if isinstance(value, dict):
            for key in [key for key in value if key.startswith("_")]:
                del value[key]
    if args.terraform:
        from_terraform(baseline, json.loads(args.terraform.read_text(encoding="utf-8")))

    text = json.dumps(baseline, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
        args.output.chmod(0o600)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
