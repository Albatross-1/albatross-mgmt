"""Publish allowlisted deployment and recovery checkpoints on the MGMT controller."""

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4

from ansible import context
from ansible.plugins.callback import CallbackBase


WORKFLOWS = {
    "deploy.yml": (
        "deploy", ("preflight", "prepare_hosts", "telegraf", "postgresql", "fastapi", "nginx", "initial_backup"),
    ),
    "recover-db.yml": ("recovery", ("prepare_hosts", "postgresql", "restore")),
    "restore-db.yml": ("recovery", ("restore",)),
}
OPTIONAL = {"initial_backup"}
EC2_ID = re.compile(r"i-[a-f0-9]{8,17}")
CHECKPOINTS = {
    "preflight": "배포 파일과 인벤토리 확인",
    "prepare_hosts": "등록된 SSH 연결과 호스트 준비 확인",
    "telegraf": "Telegraf 메트릭 응답 확인",
    "postgresql": "PostgreSQL 앱 계정 준비 확인",
    "fastapi": "FastAPI의 앱 DB 조회 확인",
    "nginx": "Nginx 응답과 인스턴스 식별값 확인",
    "initial_backup": "S3 초기 백업과 매니페스트 업로드 완료",
    "restore": "복원 백업 확인과 앱 계정의 DB 조회 완료",
}


def node_id(result):
    host = result._host.get_name()
    return host if EC2_ID.fullmatch(host) else None


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "notification"
    CALLBACK_NAME = "albatross_progress"
    CALLBACK_NEEDS_ENABLED = True

    def __init__(self):
        super().__init__()
        self.snapshot = None
        self.step = None
        self.checkpoint_hosts = set()
        self.failure = None
        self.warned = False

    def v2_playbook_on_start(self, playbook):
        workflow = WORKFLOWS.get(Path(playbook._file_name).name)
        directory = os.environ.get("ALBATROSS_PROGRESS_DIR")
        if not workflow or not directory or context.CLIARGS.get("check"):
            return

        kind, self.steps = workflow
        if kind == "deploy" and os.environ.get("ALBATROSS_PROGRESS_WORKLOADS_PREPARED") == "1":
            self.steps = tuple(step for step in self.steps if step not in {"prepare_hosts", "telegraf"})
        vpc = os.environ.get("ALBATROSS_PROGRESS_VPC_ID", "")
        inventory_set = os.environ.get("ALBATROSS_PROGRESS_INVENTORY_SET", "")
        incident = os.environ.get("ALBATROSS_PROGRESS_INCIDENT_ID", "") if kind == "recovery" else ""
        valid_vpc = re.fullmatch(r"vpc-[a-f0-9]{1,17}", vpc)
        valid_set = re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", inventory_set)
        if not (valid_vpc and valid_set):
            self._display.warning("Albatross progress needs a valid VPC ID and inventory set")
            return
        if incident and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", incident):
            self._display.warning("Albatross progress received an invalid incident ID")
            return

        target = os.environ.get("ALBATROSS_PROGRESS_TARGET_ID", "") if kind == "recovery" else ""
        if target and not EC2_ID.fullmatch(target):
            self._display.warning("Albatross progress received an invalid recovery EC2 ID")
            return
        self.target = target or None
        requested_run = os.environ.get("ALBATROSS_PROGRESS_RUN_ID")
        try:
            run_id = str(UUID(requested_run)) if requested_run else str(uuid4())
        except ValueError:
            self._display.warning("Albatross progress received an invalid run ID")
            return
        self.path = Path(directory) / f"{run_id}.json"
        self.snapshot = {
            "run_id": run_id, "kind": kind, "vpc_id": vpc, "inventory_set": inventory_set,
            "status": "running", "incident_id": incident or None, "events": [],
        }

    def v2_playbook_on_play_start(self, play):
        if self.snapshot is None:
            return
        step = play.vars.get("albatross_progress_step")
        if step not in self.steps or step == self.step:
            return
        self.finish_step()
        self.step = step
        self.checkpoint_hosts.clear()
        self.failure = None
        self.append_event("running")
        self.save()

    def v2_runner_on_ok(self, result):
        if self.step and result._task.vars.get("albatross_progress_checkpoint") is True:
            self.checkpoint_hosts.add(node_id(result))

    def v2_runner_on_failed(self, result, ignore_errors=False):
        if self.step and not ignore_errors:
            self.failure = ("Ansible 작업 실패", node_id(result))

    def v2_runner_on_unreachable(self, result):
        if self.step:
            self.failure = ("SSH 연결 실패", node_id(result))

    def v2_playbook_on_stats(self, stats):
        if self.snapshot is None or self.step is None:
            return
        self.finish_step()
        completed = {event["step"]: event["status"] for event in self.snapshot["events"]}
        passed = all(completed.get(step) == "succeeded" for step in self.steps if step not in OPTIONAL)
        failures = any(stats.failures.values()) or any(stats.dark.values())
        self.snapshot["status"] = "succeeded" if passed and not failures else "failed"
        self.save()

    def finish_step(self):
        if self.step is None:
            return
        if self.failure is not None:
            evidence, host = self.failure
            self.append_event("failed", evidence, host)
        elif self.checkpoint_hosts:
            host = next(iter(self.checkpoint_hosts)) if len(self.checkpoint_hosts) == 1 else None
            self.append_event("succeeded", CHECKPOINTS[self.step], host)
        elif (
            self.step == "telegraf"
            and any(event["step"] == "telegraf" and event["status"] == "succeeded"
                    for event in self.snapshot["events"])
        ):
            # The later Web configuration pass can skip after metrics were verified.
            self.append_event("succeeded", CHECKPOINTS[self.step])
        else:
            self.append_event("skipped")

    def append_event(self, status, evidence=None, host=None):
        events = self.snapshot["events"]
        observed_at = datetime.now(timezone.utc).isoformat()
        events.append({
            "seq": len(events) + 1, "step": self.step, "status": status, "observed_at": observed_at,
            "node_id": host or self.target, "evidence": evidence,
        })
        self.snapshot["updated_at"] = observed_at

    def save(self):
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, suffix=".tmp", delete=False) as file:
                temporary = Path(file.name)
                json.dump(self.snapshot, file, ensure_ascii=False)
            temporary.chmod(0o644)
            temporary.replace(self.path)
        except OSError:
            if not self.warned:
                self._display.warning("Could not write the Albatross progress snapshot on the controller")
                self.warned = True
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
