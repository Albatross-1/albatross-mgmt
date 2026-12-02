"""Current Linux guest statistics from the operator's read-only proc bind."""

from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Literal

from pydantic import BaseModel


class ManagementHostMetrics(BaseModel):
    status: Literal["ready", "warming_up", "unavailable"]
    observed_at: datetime | None = None
    cpu_percent: float | None = None
    memory_used_bytes: int | None = None
    memory_total_bytes: int | None = None


def cpu_counters(path: Path) -> tuple[int, int]:
    with path.open(encoding="ascii") as source:
        name, *fields = source.readline().split()
    counters = [int(field) for field in fields[:8]]
    if name != "cpu" or len(counters) < 5 or min(counters) < 0:
        raise ValueError("Invalid aggregate CPU counters")
    return sum(counters), counters[3] + counters[4]


def memory_bytes(path: Path) -> tuple[int, int]:
    values = {}
    for line in path.read_text(encoding="ascii").splitlines():
        key, _, raw = line.partition(":")
        if key in {"MemTotal", "MemAvailable"}:
            value, unit = raw.split()
            if unit != "kB":
                raise ValueError("Invalid memory unit")
            values[key] = int(value) * 1024
    total, available = values.get("MemTotal", 0), values.get("MemAvailable", -1)
    if total <= 0 or not 0 <= available <= total:
        raise ValueError("Invalid guest memory")
    return total - available, total


class ManagementHostSampler:
    def __init__(self):
        self.lock = Lock()
        self.previous: tuple[Path, int, int] | None = None

    def sample(self, directory: str) -> ManagementHostMetrics:
        if not directory or not (root := Path(directory)).is_absolute():
            return ManagementHostMetrics(status="unavailable")
        with self.lock:
            result = ManagementHostMetrics(status="unavailable")
            try:
                total, idle = cpu_counters(root / "stat")
            except (OSError, ValueError):
                self.previous = None
            else:
                result.observed_at = datetime.now(UTC)
                last, self.previous = self.previous, (root, total, idle)
                if last and last[0] == root:
                    elapsed, idle_delta = total - last[1], idle - last[2]
                    if elapsed > 0 and 0 <= idle_delta <= elapsed:
                        result.cpu_percent = round(100 * (elapsed - idle_delta) / elapsed, 2)
                result.status = "warming_up" if result.cpu_percent is None else "ready"
            try:
                result.memory_used_bytes, result.memory_total_bytes = memory_bytes(root / "meminfo")
            except (OSError, ValueError):
                result.status = "unavailable"
            else:
                result.observed_at = datetime.now(UTC)
            return result
