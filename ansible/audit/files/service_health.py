"""Check the services configured on this host and emit Telegraf line protocol."""

import http.client
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def http_healthy(port, path):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1.5)
    try:
        connection.request("GET", path)
        return connection.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def checked_unit(unit):
    if not re.fullmatch(r"[A-Za-z0-9_.@-]+\.service", unit) or unit.startswith("-"):
        raise ValueError("Invalid configured systemd unit")
    return unit


def unit_is_missing(unit):
    try:
        result = subprocess.run(
            ["systemctl", "show", "--property=LoadState", "--value", "--", checked_unit(unit)],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=1,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.stdout.strip() == "not-found"


def probe(check):
    name = check["service"]
    if not name or any(ord(char) < 32 for char in name):
        raise ValueError("Invalid service label")
    kind = check["kind"]
    if kind in {"http", "postgres"}:
        port = check["port"]
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Invalid configured port")
    if kind == "http":
        path = check["path"]
        if not re.fullmatch(r"/[A-Za-z0-9/._~-]{0,254}", path) or path.startswith("//"):
            raise ValueError("Invalid configured health path")
        available = http_healthy(port, path)
    elif kind == "postgres":
        if "installed_unit" in check and unit_is_missing(check["installed_unit"]):
            return None
        available = succeeds("pg_isready", "-q", "-h", "127.0.0.1", "-p", str(port), "-t", "1")
    elif kind == "systemd":
        unit = checked_unit(check["unit"])
        available = succeeds("systemctl", "is-active", "--quiet", unit)
    else:
        raise ValueError("Unknown configured health check")
    label = name.replace("\\", "\\\\").replace(" ", "\\ ").replace(",", "\\,").replace("=", "\\=")
    return f"service_health,service={label} value={int(available)}i"


def succeeds(*args):
    try:
        return subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def main():
    checks = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if not isinstance(checks, list) or len(checks) > 12:
        raise ValueError("Expected up to twelve configured checks")
    with ThreadPoolExecutor(max_workers=4) as executor:
        for point in executor.map(probe, checks):
            if point is not None:
                print(point)


if __name__ == "__main__":
    main()
