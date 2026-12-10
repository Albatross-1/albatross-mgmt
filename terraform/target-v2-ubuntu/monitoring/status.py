#!/usr/bin/env python3
"""서버 안에서 모니터링 상태를 짧게 보여줍니다. 사용: status.py check | alerts"""
import base64
import json
import os
import subprocess
import sys
import urllib.request

HOST = sys.argv[2] if len(sys.argv) > 2 else "127.0.0.1"
ENV_FILE = "/etc/albatross-mon/grafana.env"
# Grafana 알림 상태 -> 화면에 보여줄 이름 (Prometheus 때와 같은 firing / pending)
STATE = {"alerting": "firing", "firing": "firing", "pending": "pending"}


def get(port, path, auth=False):
    request = urllib.request.Request("http://%s:%d%s" % (HOST, port, path))
    if auth:  # 알림 클러스터 조회는 관리자 권한이 필요합니다. 비밀번호는 서버 안의 파일에서 읽습니다.
        with open(ENV_FILE) as handle:
            password = [l.split("=", 1)[1].strip() for l in handle if l.startswith("GF_SECURITY_ADMIN_PASSWORD=")][0]
        request.add_header("Authorization", "Basic " + base64.b64encode(("admin:" + password).encode()).decode())
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.read().decode()


def show(title, func):
    try:
        print("%s: %s" % (title, func()))
    except Exception as error:
        print("%s: [실패] %s" % (title, error))


def rules():
    groups = json.loads(get(3000, "/api/prometheus/grafana/api/v1/rules"))["data"]["groups"]
    return [rule for group in groups for rule in group["rules"]]


def cluster():
    # /api/alertmanager/.../status 는 Grafana 13에서 클러스터가 켜져 있어도 disabled로 보여서, 지표로 확인합니다.
    values = {}
    for line in get(3000, "/metrics").splitlines():
        for name in ("members", "failed_peers"):
            if line.startswith("grafana_alertmanager_cluster_%s " % name):
                values[name] = int(float(line.split()[-1]))
    if "members" not in values:
        return "[알 수 없음] 클러스터 지표가 없어요"
    ok = values["members"] >= 2 and values.get("failed_peers", 0) == 0
    return "%s, 서버 %d대 연결, 연결 실패 %d대" % ("정상" if ok else "확인 필요", values["members"], values.get("failed_peers", 0))


def telegram():
    # setup.sh 가 서버 첫 부팅 때 Parameter Store 에 Telegram 설정이 있으면 이 파일을 켭니다.
    if os.path.exists("/etc/albatross-mon/grafana/provisioning/alerting/telegram.yml"):
        return "켜짐 (서버 다운·서버 복구 알림을 보냄)"
    return "꺼짐 (Parameter Store 에 telegram 설정이 없어 알림 없이 시작함)"


def rule_summary():
    found = rules()
    bad = ["%s(%s)" % (r["name"], r.get("health")) for r in found if r.get("health") not in ("ok", "nodata")]
    return "%d개%s" % (len(found), ", 이상: " + ", ".join(bad) if bad else ", 모두 정상 평가 중")


def active_alerts():
    found = []
    for rule in rules():
        for alert in rule.get("alerts") or []:
            state = STATE.get(str(alert.get("state", "")).lower())
            if state:
                labels = alert.get("labels", {})
                found.append("%s %s [%s]" % (rule["name"], labels.get("name", labels.get("instance", "")), state))
    return "; ".join(sorted(found)) or "없음"


if sys.argv[1] == "check":
    for unit in ("docker", "albatross-recovery", "prometheus", "grafana", "loki"):
        state = subprocess.run(["systemctl", "is-active", unit], stdout=subprocess.PIPE, universal_newlines=True)
        print("서비스 %s: %s" % (unit, state.stdout.strip()))
    show("Grafana", lambda: "정상, 버전 %s" % json.loads(get(3000, "/api/health"))["version"])
    show("Loki", lambda: get(3100, "/ready").strip())
    show("Grafana 알림 클러스터", cluster)
    show("Grafana 알림 규칙", rule_summary)
    show("Telegram 알림", telegram)
    show("수집 대상", lambda: ", ".join("%s %s=%s" % (t["labels"]["job"], t["labels"]["instance"], t["health"])
                                     for t in json.loads(get(9090, "/api/v1/targets"))["data"]["activeTargets"]))
    show("EC2 지표", lambda: "조회 성공=%s, 서버 %d대" % (
        (lambda m: (m.split("albatross_collect_success ")[-1].split("\n")[0], m.count("\nalbatross_instance_state{")))(
            get(9100, "/metrics"))))

show("Grafana 알림", active_alerts)
show("자동 조치 기록", lambda: "; ".join(
    line.replace("albatross_recovery_actions_total", "") for line in get(9100, "/metrics").split("\n")
    if line.startswith("albatross_recovery_actions_total{")) or "없음")
