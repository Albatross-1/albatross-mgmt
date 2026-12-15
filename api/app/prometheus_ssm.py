import http.client
import json
import socket
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

MAX_INDEX_BYTES = 256 * 1024


class MonitoringStatus(BaseModel):
    status: Literal["observed", "preparing", "awaiting_samples", "unavailable", "permission_denied", "not_monitored"]
    reason: str | None = None


class NodeMonitoringStatus(MonitoringStatus):
    availability_zone: str | None


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path: Path):
        super().__init__("localhost", timeout=8)
        self.path = path

    def connect(self) -> None:
        transport = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            transport.settimeout(self.timeout)
            transport.connect(str(self.path))
        except OSError:
            transport.close()
            raise
        self.sock = transport


@dataclass(frozen=True)
class UnixQuery:
    path: Path

    def get_json(self, request_path: str) -> object:
        connection = UnixHTTPConnection(self.path)
        try:
            connection.request("GET", request_path)
            with connection.getresponse() as response:
                if response.status in {401, 403}:
                    raise PermissionError("Read endpoint denied access")
                if response.status != 200:
                    raise OSError("Read endpoint unavailable")
                return json.load(response)
        except http.client.HTTPException as exc:
            raise OSError("Invalid HTTP response") from exc
        finally:
            connection.close()


def indexed_stacks(directory: Path) -> dict | None:
    try:
        with (directory / "status.json").open("rb") as index:
            raw = index.read(MAX_INDEX_BYTES + 1)
        if len(raw) > MAX_INDEX_BYTES:
            return {}
        data = json.loads(raw)
        if isinstance(data, dict) and data.get("version") == 1 and isinstance(data.get("stacks"), dict):
            return data["stacks"]
    except PermissionError:
        return None
    except (OSError, ValueError):
        pass
    return {}


@dataclass(frozen=True)
class PrometheusRoutes:
    directory: Path
    stack_id: str
    region: str
    vpc_id: str
    stacks: dict | None

    def monitors_az(self, az: str) -> bool:
        stack = (self.stacks or {}).get(self.stack_id)
        if isinstance(stack, dict) and stack.get("region") == self.region and stack.get("vpc_id") in (None, self.vpc_id):
            zones = stack.get("zones")
            if isinstance(zones, dict):
                # 모니터링이 한 AZ에만 있으면(target-v2의 AZ B) 모든 AZ의 노드를 그 서버가 맡는다.
                return az in zones or len(zones) == 1
        return az in {self.region + "a", self.region + "c"}

    def route_az(self, az: str) -> str:
        """노드 AZ를 조회할 모니터링 AZ로 바꾼다. 게시된 모니터링 AZ가 하나뿐이면 모든 노드가 그 AZ로 간다."""
        stack = (self.stacks or {}).get(self.stack_id)
        zones = stack.get("zones") if isinstance(stack, dict) and stack.get("region") == self.region else None
        if isinstance(zones, dict) and az not in zones and len(zones) == 1:
            return next(iter(zones))
        return az

    def zone(self, az: str, *, channel: Literal["prometheus", "loki"] = "prometheus",
             monitor_ids: set[str] | None = None) -> tuple[MonitoringStatus, UnixQuery | None]:
        az = self.route_az(az)

        def unavailable(reason: str) -> tuple[MonitoringStatus, None]:
            return MonitoringStatus(status="unavailable", reason=reason), None

        denied = MonitoringStatus(status="permission_denied", reason="access_denied"), None
        if self.stacks is None:
            return denied
        stack = self.stacks.get(self.stack_id)
        if not isinstance(stack, dict) or stack.get("region") != self.region:
            return unavailable("route_missing")
        zones = stack.get("zones")
        zone = zones.get(az) if isinstance(zones, dict) else None
        if channel == "loki" and isinstance(zone, dict):
            zone = zone.get("loki")
        if not isinstance(zone, dict):
            return unavailable("route_missing")
        try:
            checked_at = datetime.fromisoformat(zone["checked_at"])
            age = (datetime.now(UTC) - checked_at).total_seconds()
        except (ValueError, TypeError, KeyError):
            return unavailable("route_stale")
        if not -5 <= age <= 90:
            return unavailable("route_stale")

        reason = zone.get("reason")
        published_vpc = stack.get("vpc_id")
        if published_vpc is None and zone.get("state") == "unavailable":
            if reason == "permission_denied":
                return denied
            if reason == "aws_login_required":
                return unavailable(reason)
        if published_vpc != self.vpc_id:
            return unavailable("scope_mismatch")
        if zone.get("state") == "connecting":
            return MonitoringStatus(status="preparing", reason="connecting"), None
        if zone.get("state") != "ready":
            if reason == "permission_denied":
                return denied
            return unavailable("aws_login_required" if reason == "aws_login_required" else "route_unavailable")
        if monitor_ids is not None:
            monitor_id = zone.get("instance_id")
            if not isinstance(monitor_id, str) or monitor_id not in monitor_ids:
                return unavailable("monitor_identity_mismatch")

        suffix = "-loki" if channel == "loki" else ""
        expected = f"{self.stack_id}-{az}{suffix}.sock"
        compact = f"{sha256(expected.encode()).hexdigest()[:32]}.sock"
        name = zone.get("socket")
        if Path(expected).name != expected or name not in (expected, compact):
            return unavailable("socket_unavailable")
        path = self.directory / name
        try:
            if stat.S_ISSOCK(path.lstat().st_mode):
                return MonitoringStatus(status="awaiting_samples", reason="no_samples"), UnixQuery(path)
        except PermissionError:
            return denied
        except OSError:
            pass
        return unavailable("socket_unavailable")
