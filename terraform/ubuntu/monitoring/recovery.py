#!/usr/bin/env python3
"""EC2 상태를 Prometheus 지표로 제공하고, Alertmanager 알림을 받으면 기존 서버를 다시 켭니다.

자동 조치: 중지됨 -> start, 인스턴스 상태 검사 실패 -> reboot
하지 않는 것: 삭제된 서버 재생성, 태그 AutoRecover=false 서버 조치
"""
import json
import os
import subprocess
import threading
import time
from urllib.request import urlopen
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PROJECT = os.environ["PROJECT"]
REGION = os.environ["REGION"]
LISTEN = os.getenv("LISTEN", "127.0.0.1")
POLL = int(os.getenv("POLL_SECONDS", "15"))
COOLDOWN = int(os.getenv("COOLDOWN_SECONDS", "240"))  # 같은 서버를 다시 조치하기까지 대기
MAX_PER_HOUR = int(os.getenv("MAX_PER_HOUR", "3"))
TELEGRAF_ROLES = {"web", "api", "db", "db_standby", "db_restore", "monitoring"}
ACTIONS = {"InstanceStopped": "start-instances", "InstanceStatusCheckFailed": "reboot-instances"}

lock = threading.Lock()
snapshot = {"ok": False, "time": 0, "instances": []}
last_start = {}
attempts = {}  # 인스턴스 ID -> 조치 시각 목록
results = {}   # (id, name, action, result) -> 횟수


def log(*parts):
    print(*parts, flush=True)


def aws(*args):
    done = subprocess.run(["aws", "ec2", *args, "--region", REGION, "--output", "json"],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=30,
                          env={**os.environ, "HOME": "/tmp"})
    if done.returncode != 0:
        raise RuntimeError(done.stderr.strip()[-300:])
    return json.loads(done.stdout or "{}")


def collect(instance_id=None):
    """이 프로젝트의 EC2와 상태 검사 결과를 조회합니다."""
    query = ["describe-instances", "--filters", "Name=tag:Project,Values=" + PROJECT]
    if instance_id:
        query.append("Name=instance-id,Values=" + instance_id)
    found = []
    for reservation in aws(*query).get("Reservations", []):
        for item in reservation["Instances"]:
            tags = {t["Key"]: t["Value"] for t in item.get("Tags", [])}
            found.append({
                "id": item["InstanceId"], "name": tags.get("Name", item["InstanceId"]),
                "az": item["Placement"]["AvailabilityZone"], "state": item["State"]["Name"],
                "ip": item.get("PrivateIpAddress"), "role": tags.get("Role"),
                "auto": tags.get("AutoRecover", "true").lower() != "false", "checks": {},
            })
    running = [i["id"] for i in found if i["state"] == "running"]
    if running:
        statuses = aws("describe-instance-status", "--instance-ids", *running).get("InstanceStatuses", [])
        by_id = {s["InstanceId"]: s for s in statuses}
        for item in found:
            status = by_id.get(item["id"])
            if status:
                item["checks"] = {
                    "instance": status["InstanceStatus"]["Status"] != "impaired",
                    "system": status["SystemStatus"]["Status"] != "impaired",
                }
    return found


def rule_ready():
    """Ubuntu uses Prometheus rules and Alertmanager's recovery webhook."""
    def get(path):
        with urlopen("http://127.0.0.1:9090/api/v1/" + path, timeout=2) as response:
            return json.load(response)["data"]

    try:
        return (any(rule["name"] == "InstanceStopped" and rule["health"] == "ok"
                    for group in get("rules?type=alert")["groups"] for rule in group["rules"])
                and bool(get("alertmanagers")["activeAlertmanagers"]))
    except (OSError, ValueError, KeyError, TypeError) as error:
        log("recovery rule check failed:", error)
        return False


def available(ident, now):
    history = [t for t in attempts.get(ident, []) if now - t < 3600]
    return len(history) < MAX_PER_HOUR and (not history or now - history[-1] >= COOLDOWN)


def poll_forever():
    while True:
        try:
            found = collect()
            ready = rule_ready()
            with lock:
                snapshot.update(ok=True, ready=ready, time=time.time(), instances=found)
        except Exception as error:  # 조회 실패 시 오래된 상태는 내보내지 않습니다.
            log("collect failed:", error)
            with lock:
                snapshot.update(ok=False, instances=[])
        time.sleep(POLL)


def labels(**values):
    return "{%s}" % ",".join('%s="%s"' % (k, str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " "))
                             for k, v in values.items())


def metrics():
    with lock:
        lines = ["# TYPE albatross_collect_success gauge", "albatross_collect_success %d" % snapshot["ok"],
                 "albatross_collect_timestamp_seconds %f" % snapshot["time"],
                 "# TYPE albatross_instance_state gauge"]
        for i in snapshot["instances"]:
            base = {"instance_id": i["id"], "name": i["name"], "az": i["az"]}
            lines.append("albatross_instance_state%s 1" % labels(**base, state=i["state"]))
            lines.append("albatross_instance_auto_recover%s %d" % (labels(**base), i["auto"]))
            key = labels(instance_id=i["id"])
            ready = (i["state"] == "running" and i["auto"] and snapshot.get("ready", False)
                     and available(i["id"], time.time()))
            lines.append("albatross_recovery_ready%s %d" % (key, ready))
            if i["id"] in last_start:
                lines.append("albatross_recovery_start_seconds%s %f" % (key, last_start[i["id"]]))
            for check, ok in i["checks"].items():
                lines.append("albatross_instance_status_ok%s %d" % (labels(**base, check=check), ok))
        lines.append("# TYPE albatross_recovery_actions_total counter")
        for (ident, name, action, result), count in results.items():
            lines.append("albatross_recovery_actions_total%s %d"
                         % (labels(instance_id=ident, name=name, action=action, result=result), count))
    return "\n".join(lines) + "\n"


def telegraf_targets():
    with lock:
        if not snapshot["ok"]:
            return None
        instances = [
            item for item in snapshot["instances"]
            if item["state"] == "running" and item["ip"] and item["role"] in TELEGRAF_ROLES
        ]
    return [
        {
            "targets": [f"{item['ip']}:9273"],
            "labels": {
                "instance_id": item["id"], "name": item["name"],
                "role": item["role"], "az": item["az"], "project": PROJECT,
            },
        }
        for item in instances
    ]


def record(item, action, result):
    with lock:
        key = (item["id"], item["name"], action, result)
        results[key] = results.get(key, 0) + 1
    log("recovery:", item["name"], item["id"], action, result)


def recover(alertname, instance_id):
    """알림을 믿고 바로 실행하지 않고, 현재 상태를 다시 확인한 뒤 조치합니다."""
    action = ACTIONS[alertname]
    found = collect(instance_id)  # 프로젝트 태그가 다르면 빈 목록
    if len(found) != 1:
        return
    item = found[0]
    needed = (item["state"] == "stopped" if action == "start-instances"
              else item["state"] == "running" and item["checks"].get("instance") is False)
    if not needed:
        return
    if not item["auto"]:
        return record(item, action, "skipped_disabled")
    now = time.time()
    with lock:
        history = [t for t in attempts.get(instance_id, []) if now - t < 3600]
        if history and now - history[-1] < COOLDOWN:
            return
        limited = len(history) >= MAX_PER_HOUR
        if not limited:
            history.append(now)
        attempts[instance_id] = history
    if limited:
        return record(item, action, "skipped_limit")
    try:
        result = aws(action, "--instance-ids", instance_id)
        # 알림이 여러 번 와도 실제 stopped → pending 응답을 받은 요청만 기록한다.
        for change in result.get("StartingInstances", []):
            if (action == "start-instances" and change["InstanceId"] == instance_id
                    and change["PreviousState"]["Name"] == "stopped" and change["CurrentState"]["Name"] == "pending"):
                with lock:
                    last_start[instance_id] = time.time()
    except Exception:
        record(item, action, "error")
        raise
    record(item, action, "requested")


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body="", kind="text/plain; version=0.0.4; charset=utf-8"):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/targets":
            targets = telegraf_targets()
            if targets is None:
                return self.reply(503)
            return self.reply(200, json.dumps(targets), "application/json")
        if self.path != "/metrics":
            return self.reply(404)
        self.reply(200, metrics())

    def do_POST(self):
        if self.path != "/webhook":
            return self.reply(404)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            alerts = json.loads(self.rfile.read(min(length, 1 << 20)))["alerts"]
        except (ValueError, KeyError, TypeError):
            return self.reply(400)
        failed = False
        for alert in alerts:
            name = alert.get("labels", {}).get("alertname")
            ident = alert.get("labels", {}).get("instance_id", "")
            if alert.get("status") != "firing" or name not in ACTIONS or not ident.startswith("i-"):
                continue
            try:
                recover(name, ident)
            except Exception as error:
                log("recovery failed:", ident, error)
                failed = True
        self.reply(500 if failed else 200)  # 500이면 Alertmanager가 다시 보냅니다.

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    threading.Thread(target=poll_forever, daemon=True).start()
    ThreadingHTTPServer((LISTEN, 9100), Handler).serve_forever()
