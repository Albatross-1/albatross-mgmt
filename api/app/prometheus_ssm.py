import http.client  # Prometheus SSM 연결에 필요한 http.client 모듈을 불러온다
import json  # Prometheus SSM 연결에 필요한 json 모듈을 불러온다
import socket  # Prometheus SSM 연결에 필요한 socket 모듈을 불러온다
import stat  # Prometheus SSM 연결에 필요한 stat 모듈을 불러온다
from dataclasses import dataclass  # dataclasses에서 dataclass을 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from hashlib import sha256  # hashlib에서 sha256를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다

from pydantic import BaseModel  # pydantic에서 BaseModel을 가져온다

MAX_INDEX_BYTES = 256 * 1024  # Prometheus SSM 연결의 MAX_INDEX_BYTES을 정한다


class MonitoringStatus(BaseModel):  # Prometheus SSM 연결 요청이나 응답에서 MonitoringStatus을 검증할 기준을 정한다
    status: Literal["observed", "preparing", "awaiting_samples", "unavailable", "permission_denied", "not_monitored"]  # 상태 필드의 자료형을 지정한다
    reason: str | None = None  # 사유 값이 아직 없음을 나타낸다


class NodeMonitoringStatus(MonitoringStatus):  # Prometheus SSM 연결 관련 데이터와 동작을 NodeMonitoringStatus 클래스에 모은다
    availability_zone: str | None  # 가용 영역 필드의 자료형을 지정한다


class UnixHTTPConnection(http.client.HTTPConnection):  # Prometheus SSM 연결 관련 데이터와 동작을 UnixHTTPConnection 클래스에 모은다
    def __init__(self, path: Path):  # Prometheus SSM 연결 객체의 초기 상태와 사용할 자원을 설정한다
        super().__init__("localhost", timeout=8)  # Prometheus SSM 연결에서 super을 호출한다
        self.path = path  # Prometheus SSM 연결의 경로를 정한다

    def connect(self) -> None:  # Prometheus SSM 연결에서 저장소에 접속할 연결을 준비한다
        transport = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)  # socket 호출 결과를 transport 값으로 사용한다
        try:  # Prometheus SSM 연결 작업 중 발생할 예외를 이 범위에서 처리한다
            transport.settimeout(self.timeout)  # Prometheus SSM 연결에서 settimeout을 호출한다
            transport.connect(str(self.path))  # Prometheus SSM 연결에서 connect을 호출한다
        except OSError:  # Prometheus SSM 연결에서 OSError을 받아 처리한다
            transport.close()  # transport을 닫는다
            raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        self.sock = transport  # Prometheus SSM 연결의 sock을 정한다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class UnixQuery:  # Prometheus SSM 연결 관련 데이터와 동작을 UnixQuery 클래스에 모은다
    path: Path  # 경로 필드의 자료형을 지정한다

    def get_json(self, request_path: str) -> object:  # Prometheus SSM 연결에서 json을 가져온다
        connection = UnixHTTPConnection(self.path)  # UnixHTTPConnection 호출 결과를 연결 값으로 사용한다
        try:  # Prometheus SSM 연결 작업 중 발생할 예외를 이 범위에서 처리한다
            connection.request("GET", request_path)  # Prometheus SSM 연결에서 request을 호출한다
            with connection.getresponse() as response:  # Prometheus SSM 연결 처리 후 자원을 정리할 수 있게 범위를 정한다
                if response.status in {401, 403}:  # response.status 조건에 따라 Prometheus SSM 연결 처리를 나눈다
                    raise PermissionError("Read endpoint denied access")  # Prometheus SSM 연결에서 PermissionError을 호출부에 전달한다
                if response.status != 200:  # response.status 값이 비교 기준과 일치하는지 확인한다
                    raise OSError("Read endpoint unavailable")  # Prometheus SSM 연결에서 OSError을 호출부에 전달한다
                return json.load(response)  # load 호출 결과를 반환한다
        except http.client.HTTPException as exc:  # Prometheus SSM 연결에서 HTTPException을 받아 처리한다
            raise OSError("Invalid HTTP response") from exc  # Prometheus SSM 연결에서 OSError을 호출부에 전달한다
        finally:  # Prometheus SSM 연결 성공 여부와 관계없이 마무리한다
            connection.close()  # 연결을 닫는다


def indexed_stacks(directory: Path) -> dict | None:  # Prometheus SSM 연결의 indexed_stacks 결과를 dict | None 형식으로 반환한다
    try:  # Prometheus SSM 연결 작업 중 발생할 예외를 이 범위에서 처리한다
        with (directory / "status.json").open("rb") as index:  # Prometheus SSM 연결 처리 후 자원을 정리할 수 있게 범위를 정한다
            raw = index.read(MAX_INDEX_BYTES + 1)  # read 호출 결과를 원본 값 값으로 사용한다
        if len(raw) > MAX_INDEX_BYTES:  # Prometheus SSM 연결에서 항목 수가 허용 범위에 있는지 확인한다
            return {}  # Prometheus SSM 연결 처리 결과를 호출부에 반환한다
        data = json.loads(raw)  # JSON을 해석해 데이터를 얻는다
        if isinstance(data, dict) and data.get("version") == 1 and isinstance(data.get("stacks"), dict):  # Prometheus SSM 연결 값의 자료형을 검사한다
            return data["stacks"]  # Prometheus SSM 연결 처리 결과를 호출부에 반환한다
    except PermissionError:  # Prometheus SSM 연결에서 PermissionError을 받아 처리한다
        return None  # Prometheus SSM 연결 결과가 없음을 반환한다
    except (OSError, ValueError):  # Prometheus SSM 연결에서 OSError, ValueError을 받아 처리한다
        pass  # 이 분기에서는 추가 처리 없이 진행한다
    return {}  # Prometheus SSM 연결 처리 결과를 호출부에 반환한다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class PrometheusRoutes:  # Prometheus SSM 연결 관련 데이터와 동작을 PrometheusRoutes 클래스에 모은다
    directory: Path  # 디렉터리 필드의 자료형을 지정한다
    stack_id: str  # 스택 ID 필드의 자료형을 지정한다
    region: str  # 리전 필드의 자료형을 지정한다
    vpc_id: str  # VPC ID 필드의 자료형을 지정한다
    stacks: dict | None  # 스택 목록 필드의 자료형을 지정한다

    def monitors_az(self, az: str) -> bool:  # Prometheus SSM 연결에서 monitors_az 조건을 판정한다
        stack = (self.stacks or {}).get(self.stack_id)  # 스택 값을 결정할 조건을 비교한다
        if isinstance(stack, dict) and stack.get("region") == self.region and stack.get("vpc_id") in (None, self.vpc_id):  # Prometheus SSM 연결 값의 자료형을 검사한다
            zones = stack.get("zones")  # 영역 목록을 읽고 키가 없을 때의 처리를 정한다
            if isinstance(zones, dict):  # Prometheus SSM 연결 값의 자료형을 검사한다
                # 모니터링이 한 AZ에만 있으면(target-v2의 AZ B) 모든 AZ의 노드를 그 서버가 맡는다.
                return az in zones or len(zones) == 1  # Prometheus SSM 연결의 조건 충족 여부를 반환한다
        return az in {self.region + "a", self.region + "c"}  # Prometheus SSM 연결 처리 결과를 호출부에 반환한다

    def route_az(self, az: str) -> str:  # Prometheus SSM 연결의 route_az 결과를 str 형식으로 반환한다
        """노드 AZ를 조회할 모니터링 AZ로 바꾼다. 게시된 모니터링 AZ가 하나뿐이면 모든 노드가 그 AZ로 간다."""  # Prometheus SSM 연결 모듈의 책임을 문서화한다
        stack = (self.stacks or {}).get(self.stack_id)  # 스택 값을 결정할 조건을 비교한다
        zones = stack.get("zones") if isinstance(stack, dict) and stack.get("region") == self.region else None  # 영역 목록을 읽고 키가 없을 때의 처리를 정한다
        if isinstance(zones, dict) and az not in zones and len(zones) == 1:  # Prometheus SSM 연결 값의 자료형을 검사한다
            return next(iter(zones))  # next 호출 결과를 반환한다
        return az  # 가용 영역을 호출부에 반환한다

    def zone(self, az: str, *, channel: Literal["prometheus", "loki"] = "prometheus",  # 가용 영역, channel을 받아 Prometheus SSM 연결의 zone 작업을 처리한다
             monitor_ids: set[str] | None = None) -> tuple[MonitoringStatus, UnixQuery | None]:  # monitor_ids 값을 결정할 조건을 비교한다
        az = self.route_az(az)  # route_az 호출 결과를 가용 영역 값으로 사용한다

        def unavailable(reason: str) -> tuple[MonitoringStatus, None]:  # Prometheus SSM 연결의 unavailable 결과를 tuple[MonitoringStatus, None] 형식으로 반환한다
            return MonitoringStatus(status="unavailable", reason=reason), None  # MonitoringStatus 호출 결과를 반환한다

        denied = MonitoringStatus(status="permission_denied", reason="access_denied"), None  # MonitoringStatus 호출 결과를 denied 값으로 사용한다
        if self.stacks is None:  # self.stacks 값이 있는지 확인한다
            return denied  # denied를 호출부에 반환한다
        stack = self.stacks.get(self.stack_id)  # get 호출 결과를 스택 값으로 사용한다
        if not isinstance(stack, dict) or stack.get("region") != self.region:  # Prometheus SSM 연결에서 예상한 자료형과 다른지 확인한다
            return unavailable("route_missing")  # unavailable 호출 결과를 반환한다
        zones = stack.get("zones")  # 영역 목록을 읽고 키가 없을 때의 처리를 정한다
        zone = zones.get(az) if isinstance(zones, dict) else None  # 조건에 맞춰 영역을 선택한다
        if channel == "loki" and isinstance(zone, dict):  # Prometheus SSM 연결 값의 자료형을 검사한다
            zone = zone.get("loki")  # Loki 항목을 읽어 영역 값으로 사용한다
        if not isinstance(zone, dict):  # Prometheus SSM 연결에서 예상한 자료형과 다른지 확인한다
            return unavailable("route_missing")  # unavailable 호출 결과를 반환한다
        try:  # Prometheus SSM 연결 작업 중 발생할 예외를 이 범위에서 처리한다
            checked_at = datetime.fromisoformat(zone["checked_at"])  # fromisoformat 호출 결과를 확인 시각 값으로 사용한다
            age = (datetime.now(UTC) - checked_at).total_seconds()  # 현재 시점을 age 값으로 기록한다
        except (ValueError, TypeError, KeyError):  # Prometheus SSM 연결에서 ValueError, TypeError, KeyError을 받아 처리한다
            return unavailable("route_stale")  # unavailable 호출 결과를 반환한다
        if not -5 <= age <= 90:  # Prometheus SSM 연결 조건이 성립하지 않는 경우를 처리한다
            return unavailable("route_stale")  # unavailable 호출 결과를 반환한다

        reason = zone.get("reason")  # 사유를 읽고 키가 없을 때의 처리를 정한다
        published_vpc = stack.get("vpc_id")  # VPC ID 항목을 읽어 published_vpc 값으로 사용한다
        if published_vpc is None and zone.get("state") == "unavailable":  # 상태 값이 있는지 확인한다
            if reason == "permission_denied":  # 사유 값이 비교 기준과 일치하는지 확인한다
                return denied  # denied를 호출부에 반환한다
            if reason == "aws_login_required":  # 사유 값이 비교 기준과 일치하는지 확인한다
                return unavailable(reason)  # unavailable 호출 결과를 반환한다
        if published_vpc != self.vpc_id:  # Prometheus SSM 연결의 VPC 식별자 조건을 검사한다
            return unavailable("scope_mismatch")  # unavailable 호출 결과를 반환한다
        if zone.get("state") == "connecting":  # 상태 값이 비교 기준과 일치하는지 확인한다
            return MonitoringStatus(status="preparing", reason="connecting"), None  # MonitoringStatus 호출 결과를 반환한다
        if zone.get("state") != "ready":  # 상태 값이 비교 기준과 일치하는지 확인한다
            if reason == "permission_denied":  # 사유 값이 비교 기준과 일치하는지 확인한다
                return denied  # denied를 호출부에 반환한다
            return unavailable("aws_login_required" if reason == "aws_login_required" else "route_unavailable")  # unavailable 호출 결과를 반환한다
        if monitor_ids is not None:  # monitor_ids 값이 있는지 확인한다
            monitor_id = zone.get("instance_id")  # 인스턴스 ID 항목을 읽어 monitor_id 값으로 사용한다
            if not isinstance(monitor_id, str) or monitor_id not in monitor_ids:  # Prometheus SSM 연결에서 예상한 자료형과 다른지 확인한다
                return unavailable("monitor_identity_mismatch")  # unavailable 호출 결과를 반환한다

        suffix = "-loki" if channel == "loki" else ""  # 접미사 값을 결정할 조건을 비교한다
        expected = f"{self.stack_id}-{az}{suffix}.sock"  # 예상을 현재 값에 맞춰 구성한다
        compact = f"{sha256(expected.encode()).hexdigest()[:32]}.sock"  # compact을 현재 값에 맞춰 구성한다
        name = zone.get("socket")  # 소켓 항목을 읽어 이름 값으로 사용한다
        if Path(expected).name != expected or name not in (expected, compact):  # 경로 값이 비교 기준과 일치하는지 확인한다
            return unavailable("socket_unavailable")  # unavailable 호출 결과를 반환한다
        path = self.directory / name  # Prometheus SSM 연결의 경로를 정한다
        try:  # Prometheus SSM 연결 작업 중 발생할 예외를 이 범위에서 처리한다
            if stat.S_ISSOCK(path.lstat().st_mode):  # stat.S_ISSOCK 조건에 따라 Prometheus SSM 연결 처리를 나눈다
                return MonitoringStatus(status="awaiting_samples", reason="no_samples"), UnixQuery(path)  # MonitoringStatus 호출 결과를 반환한다
        except PermissionError:  # Prometheus SSM 연결에서 PermissionError을 받아 처리한다
            return denied  # denied를 호출부에 반환한다
        except OSError:  # Prometheus SSM 연결에서 OSError을 받아 처리한다
            pass  # 이 분기에서는 추가 처리 없이 진행한다
        return unavailable("socket_unavailable")  # unavailable 호출 결과를 반환한다
