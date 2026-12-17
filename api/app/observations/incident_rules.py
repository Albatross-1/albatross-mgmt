"""Pure transitions between positively observed states. Missing data is not a recovery."""
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from ..inventory import Instance

SERVICES = {"web": "Nginx", "api": "FastAPI", "db": "PostgreSQL",
            "db_standby": "PostgreSQL", "db_restore": "PostgreSQL"}
LOAD_WINDOW = 90
HIGH_PERCENT = 90
MIN_HIGH_SAMPLES = 3


@dataclass(frozen=True)
class Reading:
    at: float
    code: str
    source: str
    # Only a positive observation may close an incident.
    healthy: bool = False


@dataclass
class Sample:
    node: Instance
    readings: dict[str, list[Reading]] = field(default_factory=dict)
    load: dict[str, list[tuple[float, float]]] = field(default_factory=dict)


@dataclass
class Context:
    destroying: bool = False
    deployed: bool = False
    maintenance: set[str] = field(default_factory=set)
    # Bounds are timestamped because a Prometheus sample can predate a job.
    jobs: list[tuple[str, float, float]] = field(default_factory=list)
    demos: list[tuple[str, str, float, float]] = field(default_factory=list)

    def origin(self, node: Instance, signal: str, reading: Reading) -> str:
        if self.destroying and reading.code not in {"system_impaired", "instance_impaired"}:
            return "planned"
        if reading.code not in {"terminated", "missing"}:
            for target, kind, start, end in self.demos:
                if target != node.id or not start <= reading.at <= end:
                    continue
                if kind == "ec2" and reading.code not in {"system_impaired", "instance_impaired"}:
                    return "demo"
                if kind == "service" and signal == SERVICES.get(node.role):
                    return "demo"
        if signal == SERVICES.get(node.role):
            if node.id in self.maintenance:
                return "planned"
            for action, start, end in self.jobs:
                if start <= reading.at <= end and action in {"stop", "start", "update_" + str(node.role)}:
                    return "planned"
        return "telemetry" if signal in {"monitor_link", "Telegraf"} else "incident"


def ec2_reading(node: Instance, at: float) -> Reading | None:
    if node.state in {"terminated", "shutting-down"}:
        return Reading(at, "terminated", "EC2")
    if node.state in {"stopping", "stopped"}:
        return Reading(at, "stopped", "EC2")
    checks = node.aws_status_checks
    if node.state != "running" or not checks or checks.status != "observed":
        return None
    if checks.system == "impaired":
        return Reading(at, "system_impaired", "EC2")
    if checks.instance == "impaired":
        return Reading(at, "instance_impaired", "EC2")
    if checks.system == checks.instance == "ok":
        return Reading(at, "checks_ok", "EC2", True)
    return None


def pressure(load: dict, at: float) -> dict:
    result = {}
    for key, series in load.items():
        before = [(sample_time, value) for sample_time, value in series if 0 < at - sample_time <= LOAD_WINDOW]
        if not before:
            continue
        recent = before[-MIN_HIGH_SAMPLES:]
        high = (len(recent) == MIN_HIGH_SAMPLES and recent[-1][0] - recent[0][0] >= 20
                and at - recent[-1][0] <= 35
                and all(later[0] - earlier[0] <= 35 for earlier, later in zip(recent, recent[1:]))
                and all(usage >= HIGH_PERCENT for _, usage in recent))
        result[key] = {"peak": round(max(usage for _, usage in before), 1), "sustained": high,
                       "samples": len(before), "last_at": isotime(before[-1][0])}
    return result


def isotime(at):
    return datetime.fromtimestamp(at, UTC).isoformat()


def advance(previous: dict, sample: Sample, context: Context, now: float) -> list[dict]:
    """Called under the scope's DB row lock. Replay of a scrape or a poll is a no-op."""
    node = sample.node
    load = previous.setdefault("load", {})
    for key in ("cpu", "memory"):
        points = dict(load.get(key, []))
        points.update(sample.load.get(key, []))
        load[key] = sorted((sample_time, usage) for sample_time, usage in points.items() if now - 2 * LOAD_WINDOW <= sample_time <= now)
    changes = []
    for signal, readings in sample.readings.items():
        state = previous.setdefault("signals", {}).setdefault(signal, {})
        for reading in sorted(readings, key=lambda value: value.at):
            if reading.at <= state.get("at", 0) or reading.at > now:
                continue
            last = state.get("at", 0)
            state["at"] = reading.at
            event = {"at": isotime(reading.at), "code": reading.code, "source": reading.source}
            record = state.get("record")
            if reading.healthy:
                state.update(baseline=True, failures=0)
                if record and record["phase"] == "open":
                    record.update(phase="recovered", recovered_at=event["at"], updated_at=event["at"])
                    record["events"].append(event)
                    changes.append(record)
                state.pop("record", None)
                state.pop("suppressed", None)
                continue
            if record:
                if record["phase"] == "open" and event["code"] != record["events"][-1]["code"]:
                    if reading.code == "terminated" and context.destroying:
                        # Planned teardown isn't proof that an earlier outage recovered.
                        continue
                    record["events"].append(event)
                    record["updated_at"] = event["at"]
                    if reading.code == "terminated":
                        record["phase"] = "terminated"
                    changes.append(record)
                continue
            origin = context.origin(node, signal, reading)
            if state.get("suppressed") == "planned":
                if origin == "planned":
                    continue
                # End of maintenance or deployment: re-evaluate persistent failures.
                state.pop("suppressed")
                state["failures"] = 0
            if state.get("suppressed") == "demo" and reading.code not in {"terminated", "missing"}:
                continue
            if origin == "demo":
                state["suppressed"] = origin
                continue
            if signal != "ec2":
                # A fresh VM may have Telegraf before any workload has ever been installed.
                if not state.get("baseline") and not (context.deployed and signal == SERVICES.get(node.role)):
                    continue
                if last and reading.at - last > 45:
                    state["failures"] = 0
                if not state.get("failures"):
                    state["first"] = event
                state["failures"] = state.get("failures", 0) + 1
                if origin != "planned" and state["failures"] < (3 if signal == "monitor_link" else 2):
                    continue
                event = state["first"]
            when = datetime.fromisoformat(event["at"]).timestamp()
            phase = "terminated" if event["code"] == "terminated" else "open"
            planned = origin == "planned"
            record = dict(id=str(uuid4()), instance_id=node.id, name=node.name or node.id,
                          role=node.role or "", az=node.availability_zone or "", signal=signal,
                          category=origin, phase="planned" if planned else phase, events=[event],
                          pressure=pressure(load, when) if origin == "incident" else {},
                          detected_at=event["at"], updated_at=event["at"], recovered_at=None)
            changes.append(record)
            if planned:
                state["suppressed"] = origin
            else:
                state["record"] = record
    return changes
