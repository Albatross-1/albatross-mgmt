#!/usr/bin/env python3
"""서버 안에서 모니터링 상태를 짧게 보여줍니다. 사용: status.py check | alerts"""
import json
import subprocess
import sys
import urllib.request

HOST = sys.argv[2] if len(sys.argv) > 2 else "127.0.0.1"


def get(port, path):
    with urllib.request.urlopen("http://%s:%d%s" % (HOST, port, path), timeout=5) as response:
        return response.read().decode()


def show(title, func):
    try:
        print("%s: %s" % (title, func()))
    except Exception as error:
        print("%s: [실패] %s" % (title, error))


if sys.argv[1] == "check":
    for unit in ("docker", "albatross-recovery", "prometheus", "alertmanager", "grafana", "loki", "telegraf"):
        state = subprocess.run(["systemctl", "is-active", unit], stdout=subprocess.PIPE, universal_newlines=True)
        print("서비스 %s: %s" % (unit, state.stdout.strip()))
    show("Alertmanager 클러스터", lambda: "%s, peer %d대" % (
        (lambda c: (c["status"], len(c.get("peers") or [])))(json.loads(get(9093, "/api/v2/status"))["cluster"])))
    show("Prometheus가 연결한 Alertmanager", lambda: "%d대" % len(
        json.loads(get(9090, "/api/v1/alertmanagers"))["data"]["activeAlertmanagers"]))
    show("수집 대상", lambda: ", ".join("%s %s=%s" % (t["labels"]["job"], t["labels"]["instance"], t["health"])
                                     for t in json.loads(get(9090, "/api/v1/targets"))["data"]["activeTargets"]))
    show("EC2 지표", lambda: "조회 성공=%s, 서버 %d대" % (
        (lambda m: (m.split("albatross_collect_success ")[-1].split("\n")[0], m.count("\nalbatross_instance_state{")))(
            get(9100, "/metrics"))))

show("Prometheus 알림", lambda: "; ".join(sorted(
    "%s %s [%s]" % (a["labels"]["alertname"], a["labels"].get("name", a["labels"].get("instance", "")), a["state"])
    for a in json.loads(get(9090, "/api/v1/alerts"))["data"]["alerts"])) or "없음")
show("자동 조치 기록", lambda: "; ".join(
    line.replace("albatross_recovery_actions_total", "") for line in get(9100, "/metrics").split("\n")
    if line.startswith("albatross_recovery_actions_total{")) or "없음")
