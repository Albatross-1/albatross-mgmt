"""Export read-only Nginx systemd properties as Telegraf line protocol."""

import re
import subprocess
import time
from pathlib import Path

STATES = ("inactive", "active", "activating", "deactivating", "reloading", "failed", "maintenance", "refreshing")
PROPERTIES = ("LoadState", "ActiveState", "NRestarts", "MainPID", "ExecMainStartTimestampMonotonic")


def collect():
    try:
        result = subprocess.run(
            ["systemctl", "show", *["--property=" + prop for prop in PROPERTIES], "--", "nginx.service"],
            capture_output=True, text=True, timeout=1, check=True,
        )
        values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        if values["LoadState"] != "loaded":
            return []
        state = STATES.index(values["ActiveState"])
        restarts, pid, started = (int(values[prop]) for prop in PROPERTIES[2:])
        boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        if not re.fullmatch(r"[a-f0-9-]{36}", boot) or min(restarts, pid, started) < 0:
            return []
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return []

    observed = time.time_ns() // 1000
    monotonic = time.monotonic_ns() // 1000
    fields = {
        "active_state": state,
        "restarts": restarts,
        "pid": pid,
        "started": started,
        "started_at": observed - (monotonic - started) if 0 < started <= monotonic else 0,
        "observed_at": observed,
    }
    return [f"nginx_runtime,boot_id={boot},field={field} value={value}i" for field, value in fields.items()]


if __name__ == "__main__":
    for point in collect():
        print(point)
