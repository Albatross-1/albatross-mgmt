"""Pure transitions between positively observed states. Missing data is not a recovery."""  # 장애 판정의 용도와 사용 조건을 설명한다
from dataclasses import dataclass, field  # dataclasses에서 dataclass, field를 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from uuid import uuid4  # uuid에서 uuid4를 가져온다

from ..inventory import Instance  # inventory에서 Instance를 가져온다

SERVICES = {"web": "Nginx", "api": "FastAPI", "db": "PostgreSQL",  # 장애 판정의 서비스 목록을 정한다
            "db_standby": "PostgreSQL", "db_restore": "PostgreSQL"}  # DB Standby 항목에 대응하는 값을 지정한다
LOAD_WINDOW = 90  # 장애 판정의 LOAD_WINDOW를 정한다
HIGH_PERCENT = 90  # 장애 판정의 HIGH_PERCENT을 정한다
MIN_HIGH_SAMPLES = 3  # 장애 판정의 MIN_HIGH_SAMPLES을 정한다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class Reading:  # 장애 판정 관련 데이터와 동작을 Reading 클래스에 모은다
    at: float  # 시각 필드의 자료형을 지정한다
    code: str  # 코드 필드의 자료형을 지정한다
    source: str  # 원본 필드의 자료형을 지정한다
    # Only a positive observation may close an incident.
    healthy: bool = False  # 정상 응답을 거짓으로 설정한다


@dataclass  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class Sample:  # 장애 판정 관련 데이터와 동작을 Sample 클래스에 모은다
    node: Instance  # 노드 필드의 자료형을 지정한다
    readings: dict[str, list[Reading]] = field(default_factory=dict)  # field 호출 결과를 readings 값으로 사용한다
    load: dict[str, list[tuple[float, float]]] = field(default_factory=dict)  # field 호출 결과를 load 값으로 사용한다


@dataclass  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class Context:  # 장애 판정 관련 데이터와 동작을 Context 클래스에 모은다
    destroying: bool = False  # destroying을 거짓으로 설정한다
    deployed: bool = False  # 배포된을 거짓으로 설정한다
    maintenance: set[str] = field(default_factory=set)  # field 호출 결과를 maintenance 값으로 사용한다
    # Bounds are timestamped because a Prometheus sample can predate a job.
    jobs: list[tuple[str, float, float]] = field(default_factory=list)  # field 호출 결과를 작업 목록 값으로 사용한다
    demos: list[tuple[str, str, float, float]] = field(default_factory=list)  # field 호출 결과를 demos 값으로 사용한다

    def origin(self, node: Instance, signal: str, reading: Reading) -> str:  # 장애 판정의 origin 결과를 str 형식으로 반환한다
        if self.destroying and reading.code not in {"system_impaired", "instance_impaired"}:  # self.destroying 조건이 성립하지 않는 경우를 처리한다
            return "planned"  # 장애 판정 처리 결과를 호출부에 반환한다
        if reading.code not in {"terminated", "missing"}:  # reading.code 조건이 성립하지 않는 경우를 처리한다
            for target, kind, start, end in self.demos:  # 장애 판정에서 target, kind, start, end를 하나씩 처리한다
                if target != node.id or not start <= reading.at <= end:  # 대상 값이 비교 기준과 일치하는지 확인한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                if kind == "ec2" and reading.code not in {"system_impaired", "instance_impaired"}:  # 유형 값이 비교 기준과 일치하는지 확인한다
                    return "demo"  # 장애 판정 처리 결과를 호출부에 반환한다
                if kind == "service" and signal == SERVICES.get(node.role):  # 서비스 값이 비교 기준과 일치하는지 확인한다
                    return "demo"  # 장애 판정 처리 결과를 호출부에 반환한다
        if signal == SERVICES.get(node.role):  # 신호 값이 비교 기준과 일치하는지 확인한다
            if node.id in self.maintenance:  # node.id 조건에 따라 장애 판정 처리를 나눈다
                return "planned"  # 장애 판정 처리 결과를 호출부에 반환한다
            for action, start, end in self.jobs:  # 장애 판정에서 action, start, end를 하나씩 처리한다
                if start <= reading.at <= end and action in {"stop", "start", "update_" + str(node.role)}:  # 시작 조건에 따라 장애 판정 처리를 나눈다
                    return "planned"  # 장애 판정 처리 결과를 호출부에 반환한다
        return "telemetry" if signal in {"monitor_link", "Telegraf"} else "incident"  # 장애 판정 처리 결과를 호출부에 반환한다


def ec2_reading(node: Instance, at: float) -> Reading | None:  # 장애 판정의 ec2_reading 결과를 Reading | None 형식으로 반환한다
    if node.state in {"terminated", "shutting-down"}:  # node.state 조건에 따라 장애 판정 처리를 나눈다
        return Reading(at, "terminated", "EC2")  # Reading 호출 결과를 반환한다
    if node.state in {"stopping", "stopped"}:  # node.state 조건에 따라 장애 판정 처리를 나눈다
        return Reading(at, "stopped", "EC2")  # Reading 호출 결과를 반환한다
    checks = node.aws_status_checks  # 장애 판정의 검사 목록을 정한다
    if node.state != "running" or not checks or checks.status != "observed":  # node.state 값이 비교 기준과 일치하는지 확인한다
        return None  # 장애 판정 결과가 없음을 반환한다
    if checks.system == "impaired":  # checks.system 값이 비교 기준과 일치하는지 확인한다
        return Reading(at, "system_impaired", "EC2")  # Reading 호출 결과를 반환한다
    if checks.instance == "impaired":  # checks.instance 값이 비교 기준과 일치하는지 확인한다
        return Reading(at, "instance_impaired", "EC2")  # Reading 호출 결과를 반환한다
    if checks.system == checks.instance == "ok":  # checks.system 값이 비교 기준과 일치하는지 확인한다
        return Reading(at, "checks_ok", "EC2", True)  # Reading 호출 결과를 반환한다
    return None  # 장애 판정 결과가 없음을 반환한다


def pressure(load: dict, at: float) -> dict:  # 장애 판정의 pressure 결과를 dict 형식으로 반환한다
    result = {}  # 결과 항목을 모을 빈 공간을 준비한다
    for key, series in load.items():  # 장애 판정에서 key, series을 하나씩 처리한다
        before = [(sample_time, value) for sample_time, value in series if 0 < at - sample_time <= LOAD_WINDOW]  # 변경 전 값을 결정할 조건을 비교한다
        if not before:  # 변경 전 조건이 성립하지 않는 경우를 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        recent = before[-MIN_HIGH_SAMPLES:]  # 지정한 위치에서 recent을 읽는다
        high = (len(recent) == MIN_HIGH_SAMPLES and recent[-1][0] - recent[0][0] >= 20  # high 값을 결정할 조건을 비교한다
                and at - recent[-1][0] <= 35  # 시각 조건도 함께 만족해야 한다
                and all(later[0] - earlier[0] <= 35 for earlier, later in zip(recent, recent[1:]))  # all 조건도 함께 만족해야 한다
                and all(usage >= HIGH_PERCENT for _, usage in recent))  # all 조건도 함께 만족해야 한다
        result[key] = {"peak": round(max(usage for _, usage in before), 1), "sustained": high,  # 결과에 키별 값을 기록한다
                       "samples": len(before), "last_at": isotime(before[-1][0])}  # 측정값 목록 항목에 대응하는 값을 지정한다
    return result  # 결과를 호출부에 반환한다


def isotime(at):  # 시각을 받아 장애 판정의 isotime 작업을 처리한다
    return datetime.fromtimestamp(at, UTC).isoformat()  # fromtimestamp 호출 결과를 반환한다


def advance(previous: dict, sample: Sample, context: Context, now: float) -> list[dict]:  # 장애 판정의 advance 결과를 list[dict] 형식으로 반환한다
    """Called under the scope's DB row lock. Replay of a scrape or a poll is a no-op."""  # 장애 판정의 용도와 사용 조건을 설명한다
    node = sample.node  # 장애 판정의 노드를 정한다
    load = previous.setdefault("load", {})  # setdefault 호출 결과를 load 값으로 사용한다
    for key in ("cpu", "memory"):  # 장애 판정에서 키를 하나씩 처리한다
        points = dict(load.get(key, []))  # 장애 판정의 측정값 목록을 정한다
        points.update(sample.load.get(key, []))  # 측정값 목록을 갱신한다
        load[key] = sorted((sample_time, usage) for sample_time, usage in points.items() if now - 2 * LOAD_WINDOW <= sample_time <= now)  # load에 키별 값을 기록한다
    changes = []  # 변경 목록 항목을 모을 빈 공간을 준비한다
    for signal, readings in sample.readings.items():  # 장애 판정에서 signal, readings을 하나씩 처리한다
        state = previous.setdefault("signals", {}).setdefault(signal, {})  # setdefault 호출 결과를 상태 값으로 사용한다
        for reading in sorted(readings, key=lambda value: value.at):  # 장애 판정에서 reading을 하나씩 처리한다
            if reading.at <= state.get("at", 0) or reading.at > now:  # 시각 조건에 따라 장애 판정 처리를 나눈다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            last = state.get("at", 0)  # 시각 항목을 읽어 마지막 값으로 사용한다
            state["at"] = reading.at  # 상태에 키별 값을 기록한다
            event = {"at": isotime(reading.at), "code": reading.code, "source": reading.source}  # 장애 판정의 이벤트를 정한다
            record = state.get("record")  # 기록을 읽고 키가 없을 때의 처리를 정한다
            if reading.healthy:  # reading.healthy 조건에 따라 장애 판정 처리를 나눈다
                state.update(baseline=True, failures=0)  # 상태를 갱신한다
                if record and record["phase"] == "open":  # 단계 값이 비교 기준과 일치하는지 확인한다
                    record.update(phase="recovered", recovered_at=event["at"], updated_at=event["at"])  # 기록을 갱신한다
                    record["events"].append(event)  # 기록을 advance 처리에 사용한다
                    changes.append(record)  # 변경 목록에 항목을 추가한다
                state.pop("record", None)  # 장애 판정에서 pop을 호출한다
                state.pop("suppressed", None)  # 장애 판정에서 pop을 호출한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            if record:  # 기록 조건에 따라 장애 판정 처리를 나눈다
                if record["phase"] == "open" and event["code"] != record["events"][-1]["code"]:  # 단계 값이 비교 기준과 일치하는지 확인한다
                    if reading.code == "terminated" and context.destroying:  # reading.code 값이 비교 기준과 일치하는지 확인한다
                        # Planned teardown isn't proof that an earlier outage recovered.
                        continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                    record["events"].append(event)  # 기록을 advance 처리에 사용한다
                    record["updated_at"] = event["at"]  # 기록에 키별 값을 기록한다
                    if reading.code == "terminated":  # reading.code 값이 비교 기준과 일치하는지 확인한다
                        record["phase"] = "terminated"  # 기록에 키별 값을 기록한다
                    changes.append(record)  # 변경 목록에 항목을 추가한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            origin = context.origin(node, signal, reading)  # origin 호출 결과를 출처 값으로 사용한다
            if state.get("suppressed") == "planned":  # suppressed 값이 비교 기준과 일치하는지 확인한다
                if origin == "planned":  # 출처 값이 비교 기준과 일치하는지 확인한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                # End of maintenance or deployment: re-evaluate persistent failures.
                state.pop("suppressed")  # 장애 판정에서 pop을 호출한다
                state["failures"] = 0  # 상태에 키별 값을 기록한다
            if state.get("suppressed") == "demo" and reading.code not in {"terminated", "missing"}:  # suppressed 값이 비교 기준과 일치하는지 확인한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            if origin == "demo":  # 출처 값이 비교 기준과 일치하는지 확인한다
                state["suppressed"] = origin  # 상태에 키별 값을 기록한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            if signal != "ec2":  # 신호 값이 비교 기준과 일치하는지 확인한다
                # A fresh VM may have Telegraf before any workload has ever been installed.
                if not state.get("baseline") and not (context.deployed and signal == SERVICES.get(node.role)):  # 기준값 값이 비교 기준과 일치하는지 확인한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                if last and reading.at - last > 45:  # 마지막 조건에 따라 장애 판정 처리를 나눈다
                    state["failures"] = 0  # 상태에 키별 값을 기록한다
                if not state.get("failures"):  # failures 조건이 성립하지 않는 경우를 처리한다
                    state["first"] = event  # 상태에 키별 값을 기록한다
                state["failures"] = state.get("failures", 0) + 1  # 상태에 키별 값을 기록한다
                if origin != "planned" and state["failures"] < (3 if signal == "monitor_link" else 2):  # planned 값이 비교 기준과 일치하는지 확인한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                event = state["first"]  # 지정한 위치에서 이벤트를 읽는다
            when = datetime.fromisoformat(event["at"]).timestamp()  # fromisoformat 호출 결과를 when 값으로 사용한다
            phase = "terminated" if event["code"] == "terminated" else "open"  # 단계 값을 결정할 조건을 비교한다
            planned = origin == "planned"  # planned 값을 결정할 조건을 비교한다
            record = dict(id=str(uuid4()), instance_id=node.id, name=node.name or node.id,  # 기록 값을 결정할 조건을 비교한다
                          role=node.role or "", az=node.availability_zone or "", signal=signal,  # 역할 값을 결정할 조건을 비교한다
                          category=origin, phase="planned" if planned else phase, events=[event],  # 조건에 맞춰 category를 선택한다
                          pressure=pressure(load, when) if origin == "incident" else {},  # pressure 값을 결정할 조건을 비교한다
                          detected_at=event["at"], updated_at=event["at"], recovered_at=None)  # 장애 판정의 감지 시각을 정한다
            changes.append(record)  # 변경 목록에 항목을 추가한다
            if planned:  # planned 조건에 따라 장애 판정 처리를 나눈다
                state["suppressed"] = origin  # 상태에 키별 값을 기록한다
            else:  # 장애 판정에서 앞 조건에 해당하지 않는 경우를 처리한다
                state["record"] = record  # 상태에 키별 값을 기록한다
    return changes  # 변경 목록을 호출부에 반환한다
