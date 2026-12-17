"""Current Linux guest statistics from the operator's read-only proc bind."""  # 관리 VM의 용도와 사용 조건을 설명한다

from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from threading import Lock  # threading에서 Lock을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다

from pydantic import BaseModel  # pydantic에서 BaseModel을 가져온다


class ManagementHostMetrics(BaseModel):  # 관리 VM 요청이나 응답에서 ManagementHostMetrics을 검증할 기준을 정한다
    status: Literal["ready", "warming_up", "unavailable"]  # 상태 필드의 자료형을 지정한다
    observed_at: datetime | None = None  # 관측 시각 값이 아직 없음을 나타낸다
    cpu_percent: float | None = None  # cpu_percent 값이 아직 없음을 나타낸다
    memory_used_bytes: int | None = None  # memory_used_bytes 값이 아직 없음을 나타낸다
    memory_total_bytes: int | None = None  # memory_total_bytes 값이 아직 없음을 나타낸다


def cpu_counters(path: Path) -> tuple[int, int]:  # 관리 VM의 cpu_counters 결과를 tuple[int, int] 형식으로 반환한다
    with path.open(encoding="ascii") as source:  # 관리 VM 처리 후 자원을 정리할 수 있게 범위를 정한다
        name, *fields = source.readline().split()  # 이름을 관련 항목에 포함한다
    counters = [int(field) for field in fields[:8]]  # counters 값을 결정할 조건을 비교한다
    if name != "cpu" or len(counters) < 5 or min(counters) < 0:  # 이름 값이 비교 기준과 일치하는지 확인한다
        raise ValueError("Invalid aggregate CPU counters")  # 관리 VM에서 ValueError을 호출부에 전달한다
    return sum(counters), counters[3] + counters[4]  # sum 호출 결과를 반환한다


def memory_bytes(path: Path) -> tuple[int, int]:  # 관리 VM의 memory_bytes 결과를 tuple[int, int] 형식으로 반환한다
    values = {}  # 값 목록 항목을 모을 빈 공간을 준비한다
    for line in path.read_text(encoding="ascii").splitlines():  # 관리 VM에서 한 줄을 하나씩 처리한다
        key, _, raw = line.partition(":")  # 키, _, 원본 값을 결과에서 나누어 받는다
        if key in {"MemTotal", "MemAvailable"}:  # 키 조건에 따라 관리 VM 처리를 나눈다
            value, unit = raw.split()  # 값, unit을 결과에서 나누어 받는다
            if unit != "kB":  # unit 값이 비교 기준과 일치하는지 확인한다
                raise ValueError("Invalid memory unit")  # 관리 VM에서 ValueError을 호출부에 전달한다
            values[key] = int(value) * 1024  # 관리 VM에서 열 순서에 맞춰 저장할 값을 바인딩한다
    total, available = values.get("MemTotal", 0), values.get("MemAvailable", -1)  # 합계, 가용을 결과에서 나누어 받는다
    if total <= 0 or not 0 <= available <= total:  # 합계 조건이 성립하지 않는 경우를 처리한다
        raise ValueError("Invalid guest memory")  # 관리 VM에서 ValueError을 호출부에 전달한다
    return total - available, total  # 관리 VM 처리 결과를 호출부에 반환한다


class ManagementHostSampler:  # 관리 VM 관련 데이터와 동작을 ManagementHostSampler 클래스에 모은다
    def __init__(self):  # 관리 VM 객체의 초기 상태와 사용할 자원을 설정한다
        self.lock = Lock()  # Lock 호출 결과를 잠금 값으로 사용한다
        self.previous: tuple[Path, int, int] | None = None  # 이전 값이 아직 없음을 나타낸다

    def sample(self, directory: str) -> ManagementHostMetrics:  # 관리 VM의 sample 결과를 ManagementHostMetrics 형식으로 반환한다
        if not directory or not (root := Path(directory)).is_absolute():  # 디렉터리 조건이 성립하지 않는 경우를 처리한다
            return ManagementHostMetrics(status="unavailable")  # ManagementHostMetrics 호출 결과를 반환한다
        with self.lock:  # 같은 관리 VM 작업이 겹치지 않도록 잠금을 유지한다
            result = ManagementHostMetrics(status="unavailable")  # ManagementHostMetrics 호출 결과를 결과 값으로 사용한다
            try:  # 관리 VM 작업 중 발생할 예외를 이 범위에서 처리한다
                total, idle = cpu_counters(root / "stat")  # 합계, idle를 결과에서 나누어 받는다
            except (OSError, ValueError):  # 관리 VM에서 OSError, ValueError을 받아 처리한다
                self.previous = None  # 이전 값이 아직 없음을 나타낸다
            else:  # 관리 VM에서 앞 조건에 해당하지 않는 경우를 처리한다
                result.observed_at = datetime.now(UTC)  # 현재 시점을 result.observed_at 값으로 기록한다
                last, self.previous = self.previous, (root, total, idle)  # 마지막을 관련 항목에 포함한다
                if last and last[0] == root:  # 마지막 값이 비교 기준과 일치하는지 확인한다
                    elapsed, idle_delta = total - last[1], idle - last[2]  # 경과 시간, idle_delta를 결과에서 나누어 받는다
                    if elapsed > 0 and 0 <= idle_delta <= elapsed:  # 경과 시간 조건에 따라 관리 VM 처리를 나눈다
                        result.cpu_percent = round(100 * (elapsed - idle_delta) / elapsed, 2)  # round 호출 결과를 result.cpu_percent 값으로 사용한다
                result.status = "warming_up" if result.cpu_percent is None else "ready"  # result.status 값을 결정할 조건을 비교한다
            try:  # 관리 VM 작업 중 발생할 예외를 이 범위에서 처리한다
                result.memory_used_bytes, result.memory_total_bytes = memory_bytes(root / "meminfo")  # 결과를 sample 처리에 사용한다
            except (OSError, ValueError):  # 관리 VM에서 OSError, ValueError을 받아 처리한다
                result.status = "unavailable"  # 관리 VM의 result.status을 정한다
            else:  # 관리 VM에서 앞 조건에 해당하지 않는 경우를 처리한다
                result.observed_at = datetime.now(UTC)  # 현재 시점을 result.observed_at 값으로 기록한다
            return result  # 결과를 호출부에 반환한다
