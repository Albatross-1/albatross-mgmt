#!/usr/bin/env python3
# EC2 상태를 Prometheus 지표로 제공하고, Grafana 알림(webhook)을 받으면 기존 서버를 다시 켭니다.
# 자동 조치: 중지됨 -> start, 인스턴스 상태 검사 실패 -> reboot
# 하지 않는 것: 삭제된 서버 재생성, 태그 AutoRecover=false 서버 조치
# 알림 문구용 정보: 서버가 내려간 이유(reason 레이블)와, 다시 올라온 서버의 복구 기록(albatross_instance_recovered)
import calendar
import datetime
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PROJECT = os.environ["PROJECT"]
REGION = os.environ["REGION"]
LISTEN = os.getenv("LISTEN", "127.0.0.1")
POLL = int(os.getenv("POLL_SECONDS", "15"))
# 같은 서버를 다시 조치하기까지 대기
COOLDOWN = int(os.getenv("COOLDOWN_SECONDS", "240"))
MAX_PER_HOUR = int(os.getenv("MAX_PER_HOUR", "3"))
ACTIONS = {"InstanceStopped": "start-instances", "InstanceStatusCheckFailed": "reboot-instances"}
# Telegraf 지표(Prometheus 형식)를 내보내는 서버: 역할(Role 태그)과 포트. Prometheus가 /targets 에서 목록을 읽어 갑니다.
TELEGRAF_ROLES = set(os.getenv("TELEGRAF_ROLES", "web,api,db,db_standby,etcd").split(","))
TELEGRAF_PORT = int(os.getenv("TELEGRAF_PORT", "9273"))
# 복구 기록을 지표로 보여 주는 시간(알림 1회분)
RECOVERED_TTL = int(os.getenv("RECOVERED_SECONDS", "600"))

# AWS가 남기는 중지·삭제 이유 코드(StateReason.Code)를 알림에 쓸 한국어로 바꿉니다. 모르는 코드는 AWS 원문을 그대로 씁니다.
STATE_CODES = {
    "Client.UserInitiatedShutdown": "사용자가 중지 또는 종료함",
    "Client.InstanceInitiatedShutdown": "서버 안에서 shutdown 명령이 실행됨",
    "Client.UserInitiatedHibernate": "사용자가 최대 절전 모드로 전환함",
    "Client.InternalError": "서버를 시작하는 중 오류가 남(디스크·암호화 키 확인)",
    "Client.VolumeLimitExceeded": "디스크 개수 또는 용량 한도를 넘음",
    "Client.InvalidSnapshot.NotFound": "스냅샷을 찾을 수 없음",
    "Server.InternalError": "AWS 내부 오류",
    "Server.ScheduledStop": "AWS 예정 작업으로 중지됨",
    "Server.SpotInstanceTermination": "스팟 서버가 회수됨",
    "Server.InsufficientInstanceCapacity": "AWS 서버 용량이 부족함",
}

lock = threading.Lock()
snapshot = {"ok": False, "time": 0, "instances": []}
last_start = {}
# 인스턴스 ID -> 조치 시각 목록
attempts = {}
# (id, name, action, result) -> 횟수
results = {}
# 인스턴스 ID -> 아직 복구되지 않은 서버의 다운 기록(since, kind, reason)
down = {}
# 인스턴스 ID -> 방금 복구된 서버의 기록(RECOVERED_TTL 초 동안 지표로 보여 줌)
recovered = {}
# 이 프로그램이 살아 있는 모습을 직접 본 서버 ID (삭제 알림을 '방금 삭제된 서버'로 좁히는 데 씁니다)
alive = set()
# 인스턴스 ID -> 살아 있다가 삭제된 서버의 기록(목록에서 사라질 때까지)
gone = {}


def log(*parts):
    print(*parts, flush=True)


def aws(*args):
    done = subprocess.run(["aws", "ec2", *args, "--region", REGION, "--output", "json"],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=30,
                          env={**os.environ, "HOME": "/tmp"})
    if done.returncode != 0:
        raise RuntimeError(done.stderr.strip()[-300:])
    return json.loads(done.stdout or "{}")


KST = datetime.timezone(datetime.timedelta(hours=9))


def kst(seconds):
    return datetime.datetime.fromtimestamp(seconds, KST).strftime("%Y-%m-%d %H:%M:%S KST")


def transition_kst(transition):
    # AWS 기록의 '(… GMT)' 시각을 한국 시간으로 바꿉니다. 형식이 다르면 그대로 둡니다.
    when = stopped_at(transition)
    return re.sub(r"\([^()]* GMT\)", "(%s)" % kst(when), transition) if when else transition


def stop_reason(code, message, transition):
    # 중지·삭제 이유: AWS가 남긴 이유 코드와 기록(시각 포함)을 한 줄로 합칩니다.
    text = STATE_CODES.get(code) or message or "AWS가 이유를 남기지 않음"
    if code:
        text += " (%s)" % code
    return text + (" / AWS 기록: " + transition_kst(transition) if transition else "")


def impaired_time(value):
    try:
        return kst(datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return str(value)


def stopped_at(transition):
    # AWS 기록 'User initiated (2026-12-03 03:11:22 GMT)' 에서 중지된 시각(초)을 읽습니다. 없으면 None.
    found = re.search(r"\((\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) GMT\)", transition or "")
    return calendar.timegm(time.strptime(found.group(1), "%Y-%m-%d %H:%M:%S")) if found else None


def impaired_reason(check, details):
    # 상태 검사 실패 이유. details 는 describe-instance-status 의 Details 목록입니다.
    who = "서버 OS 또는 네트워크가 응답하지 않음" if check == "instance" else "AWS 쪽 하드웨어 또는 네트워크 문제"
    failed = ["%s 검사 실패(시작 %s)" % (d.get("Name", "?"), impaired_time(d.get("ImpairedSince", "?")))
              for d in details if d.get("Status") == "failed"]
    return who + (" / " + ", ".join(failed) if failed else "")


def collect(instance_id=None):
    # 이 프로젝트의 EC2와 상태 검사 결과를 조회합니다.
    query = ["describe-instances", "--filters", "Name=tag:Project,Values=" + PROJECT]
    if instance_id:
        query.append("Name=instance-id,Values=" + instance_id)
    found = []
    for reservation in aws(*query).get("Reservations", []):
        for item in reservation["Instances"]:
            tags = {t["Key"]: t["Value"] for t in item.get("Tags", [])}
            state = item["State"]["Name"]
            why = item.get("StateReason") or {}
            found.append({
                "id": item["InstanceId"], "name": tags.get("Name", item["InstanceId"]),
                "az": item["Placement"]["AvailabilityZone"], "state": state,
                "ip": item.get("PrivateIpAddress", ""), "role": tags.get("Role", ""),
                "auto": tags.get("AutoRecover", "true").lower() != "false", "checks": {}, "check_reasons": {},
                "transition": item.get("StateTransitionReason", ""),
                # 켜져 있는 서버는 '내려간 이유'가 없습니다.
                "reason": "" if state in ("running", "pending") else stop_reason(
                    why.get("Code", ""), why.get("Message", ""), item.get("StateTransitionReason", "")),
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
                for check, key in (("instance", "InstanceStatus"), ("system", "SystemStatus")):
                    if not item["checks"][check]:
                        item["check_reasons"][check] = impaired_reason(check, status[key].get("Details", []))
    return found


def down_kind(item):
    # 서버가 내려가 있는지 판단합니다. 내려갔으면 (유형, 이유), 정상이거나 시작 중이면 (None, '').
    if item["state"] in ("stopped", "stopping"):
        return "중지됨", item["reason"]
    if item["state"] == "running":
        for check in ("instance", "system"):
            if item["checks"].get(check) is False:
                return "상태 검사 실패", item["check_reasons"].get(check, "")
    return None, ""


def recovery_way(item):
    # 두 AZ의 텔레그램 알림에는 관측 결과만 표시한다. 기동 요청 근거는 별도 지표로 남긴다.
    return "정상 상태 확인 · 자동 복구 " + ("켜짐" if item["auto"] else "꺼짐(AutoRecover=false)")


def track(found, now):
    # 서버가 내려갔다가 다시 정상이 되는 순간을 찾아 복구 기록을 남깁니다. lock 안에서 부릅니다.
    seen = set()
    for item in found:
        ident = item["id"]
        seen.add(ident)
        if item["state"] in ("shutting-down", "terminated"):
            # 직접 보던 서버가 삭제됨. 이 프로그램이 시작되기 전에 삭제된 옛 서버는 알리지 않습니다.
            if ident in alive:
                alive.discard(ident)
                gone[ident] = {"name": item["name"], "az": item["az"], "reason": item["reason"] or "AWS 기록 없음"}
        else:
            alive.add(ident)
        kind, reason = down_kind(item)
        before = down.get(ident)
        if kind:
            since = before["since"] if before else (stopped_at(item["transition"]) if kind == "중지됨" else None) or now
            down[ident] = {"since": since, "kind": kind, "reason": reason}
        elif item["state"] in ("shutting-down", "terminated"):
            # 삭제된 서버는 복구할 수 없습니다.
            down.pop(ident, None)
        elif item["state"] == "running" and before:
            del down[ident]
            recovered[ident] = {
                "name": item["name"], "az": item["az"], "was": before["kind"], "reason": before["reason"],
                "way": recovery_way(item), "seconds": max(1, int(now - before["since"])), "time": now,
            }
    for ident in [i for i in down if i not in seen]:
        # 목록에서 사라진 서버(삭제 후 시간이 지남)
        del down[ident]
    alive.intersection_update(seen)
    for ident in [i for i in gone if i not in seen]:
        del gone[ident]
    for ident in [i for i, r in recovered.items() if now - r["time"] > RECOVERED_TTL]:
        del recovered[ident]


def rule_ready():
    # 실제로 평가 중인 EC2 중지 알림만 시연 준비 근거로 쓴다.
    try:
        with urllib.request.urlopen("http://127.0.0.1:3000/api/prometheus/grafana/api/v1/rules", timeout=2) as response:
            groups = json.load(response)["data"]["groups"]
        return any(r["name"] == "InstanceStopped" and r.get("health") in ("ok", "nodata") and not r.get("isPaused")
                   for group in groups for r in group["rules"])
    except (OSError, ValueError, LookupError, TypeError, AttributeError):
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
                track(found, snapshot["time"])
        # 조회 실패 시 오래된 상태는 내보내지 않습니다.
        except Exception as error:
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
            # auto, reason 는 알림 문구(Telegram)에 쓰입니다. 같은 값이 두 모니터링 서버에서 똑같이 나와야 알림이 한 번만 갑니다.
            auto = "켜짐" if i["auto"] else "꺼짐(AutoRecover=false 태그)"
            why = {"reason": i["reason"]} if i["reason"] else {}
            lines.append("albatross_instance_state%s 1" % labels(**base, state=i["state"], auto=auto, **why))
            lines.append("albatross_instance_auto_recover%s %d" % (labels(**base), i["auto"]))
            key = labels(instance_id=i["id"])
            ready = i["state"] == "running" and i["auto"] and snapshot.get("ready", False) and available(i["id"], time.time())
            lines.append("albatross_recovery_ready%s %d" % (key, ready))
            if i["id"] in last_start:
                lines.append("albatross_recovery_start_seconds%s %f" % (key, last_start[i["id"]]))
            for check, ok in i["checks"].items():
                detail = {"reason": i["check_reasons"][check]} if check in i["check_reasons"] else {}
                lines.append("albatross_instance_status_ok%s %d" % (labels(**base, check=check, auto=auto, **detail), ok))
        # 방금 다시 올라온 서버. 값은 다운 시간(초, 최소 1)이며 RECOVERED_SECONDS 뒤에 사라집니다.
        lines.append("# TYPE albatross_instance_recovered gauge")
        for ident, r in recovered.items():
            lines.append("albatross_instance_recovered%s %d" % (
                labels(instance_id=ident, name=r["name"], az=r["az"], was=r["was"],
                       reason=r["reason"] or "AWS 기록 없음", way=r["way"]), r["seconds"]))
        # 방금 삭제된 서버. 같은 이름의 서버가 다시 만들어져 있으면(Terraform 교체) 알리지 않습니다.
        lines.append("# TYPE albatross_instance_terminated gauge")
        live = {i["name"] for i in snapshot["instances"] if i["state"] not in ("shutting-down", "terminated")}
        for ident, g in gone.items():
            if g["name"] not in live:
                lines.append("albatross_instance_terminated%s 1" % labels(
                    instance_id=ident, name=g["name"], az=g["az"], reason=g["reason"]))
        lines.append("# TYPE albatross_recovery_actions_total counter")
        for (ident, name, action, result), count in results.items():
            lines.append("albatross_recovery_actions_total%s %d"
                         % (labels(instance_id=ident, name=name, action=action, result=result), count))
    return "\n".join(lines) + "\n"


def telegraf_targets():
    # Prometheus http_sd 형식. 실행 중인 해당 역할 서버만 알려 주고, 중지된 서버는 목록에서 빠집니다.
    with lock:
        if not snapshot["ok"]:
            # 조회 실패 시 목록을 비우지 않고 오류로 응답 -> Prometheus가 기존 목록 유지
            return None
        found = [i for i in snapshot["instances"] if i["state"] == "running" and i["ip"] and i["role"] in TELEGRAF_ROLES]
    return [{"targets": ["%s:%d" % (i["ip"], TELEGRAF_PORT)],
             "labels": {"name": i["name"], "role": i["role"], "az": i["az"],
                        "instance_id": i["id"], "project": PROJECT}}
            for i in sorted(found, key=lambda i: i["name"])]


def record(item, action, result):
    with lock:
        key = (item["id"], item["name"], action, result)
        results[key] = results.get(key, 0) + 1
    log("recovery:", item["name"], item["id"], action, result)


def recover(alertname, instance_id):
    # 알림을 믿고 바로 실행하지 않고, 현재 상태를 다시 확인한 뒤 조치합니다.
    action = ACTIONS[alertname]
    # 프로젝트 태그가 다르면 빈 목록
    found = collect(instance_id)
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
        # 두 모니터가 동시에 알림을 받아도 실제 stopped → pending 응답을 받은 쪽만 기록한다.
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
            found = telegraf_targets()
            if found is None:
                return self.reply(503)
            return self.reply(200, json.dumps(found), "application/json")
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
        # 500이면 Grafana가 다시 보냅니다.
        self.reply(500 if failed else 200)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    threading.Thread(target=poll_forever, daemon=True).start()
    ThreadingHTTPServer((LISTEN, 9100), Handler).serve_forever()
