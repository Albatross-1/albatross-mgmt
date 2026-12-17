"""실제 PostgreSQL 관측과 Patroni의 반복 상태 메시지를 구분한다."""
from datetime import UTC, datetime, timedelta
import re
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from ..service_logs import LogLine

UNIT = "albatross-postgres-logs.service"
DB_ROLES = {"db", "db_standby"}
SEOUL = ZoneInfo("Asia/Seoul")
SAMPLE_TTL = timedelta(seconds=45)
POSITION = r"(?:[A-F0-9]{1,8}/[A-F0-9]{1,8}|-)"
WAL = re.compile(rf"(streaming|disconnected|paused) ({POSITION}) ({POSITION}) (\d{{13}}|-)")
# Loki와 API가 같은 반복 상태 문구를 판별한다. ERROR/WARNING과 역할 전환은 걸러내지 않는다.
IDLE_BODY = (
    r"(?:no action\.\s+)?I am (?:\([^)]+\),?\s+)?(?:a |the )?"
    r"(leader|secondary|replica|standby)(?:,? (?:and )?(?:following|with) (?:a |the )?leader"
    r"(?: \([^)]+\))?(?: with the lock)?| with the lock)?\.?"
)
IDLE = re.compile(r"(?:^|:\s+)" + IDLE_BODY + r"\s*$", re.I)
# 메시지 앞에는 Telegraf 포장, Patroni 시각과 INFO만 허용한다. SQL 본문의 일치 문구는 남긴다.
# LogQL 필터는 그룹 값을 읽지 않으므로 일반 괄호만 쓴다.
IDLE_FILTER = (
    r'(?i)^(message=")?([0-9:., +T-]+\s+)?(INFO:\s+)?'
    + IDLE_BODY.replace("(?:", "(") + r'(" )?\s*$'
)
STATE_FILTER = r'^(message=")?ALBPG_STATE '


class DatabaseActivity(BaseModel):
    role: Literal["primary", "secondary", "unavailable"]
    observed_at: datetime
    sql_logging: bool | None = None
    replication: Literal["streaming", "disconnected", "paused"] | None = None
    received_lsn: str | None = None
    replay_lsn: str | None = None
    pending_bytes: int | None = None
    last_replayed_at: datetime | None = None


def patroni_idle(stream: str, message: str) -> str | None:
    if stream not in {"patroni.service", "patroni"} or re.search(r"\b(ERROR|FATAL|WARNING|WARN|CRITICAL)\b", message):
        return None
    match = IDLE.search(message)
    if match:
        return "primary" if match[1].lower() == "leader" else "secondary"
    return None


def position(value: str) -> int:
    segment, offset = value.split("/")
    return (int(segment, 16) << 32) + int(offset, 16)


def replication(text: str) -> dict | None:
    match = WAL.fullmatch(text)
    if not match:
        return None
    mode, received, replay, stamp = match.groups()
    # 수신 후 아직 반영하지 않은 양이다. Primary의 최신 위치와 같다는 뜻은 아니다.
    pending = position(received) - position(replay) if "-" not in (received, replay) else None
    return dict(replication=mode, received_lsn=None if received == "-" else received,
                replay_lsn=None if replay == "-" else replay,
                pending_bytes=pending if pending is not None and 0 <= pending < 2**53 else None,
                last_replayed_at=datetime.fromtimestamp(int(stamp) / 1000, UTC) if stamp != "-" else None)


def read_state(message: str, observed: datetime) -> DatabaseActivity | None:
    if message == "ALBPG_STATE unavailable 0 - - - -":
        return DatabaseActivity(role="unavailable", observed_at=observed)
    state = re.fullmatch(r"ALBPG_STATE (primary|secondary) ([01]) (.+)", message)
    if not state:
        return None
    wal = {} if state[1] == "primary" and state[3] == "- - - -" else replication(state[3])
    if wal is None or (state[1] == "primary" and wal):
        return None
    return DatabaseActivity(role=state[1], observed_at=observed, sql_logging=state[2] == "1", **wal)


def wal_text(message: str) -> str | None:
    raw = message.removeprefix("ALBPG_WAL ")
    wal, _, before = raw.rpartition(" ")
    sample = replication(wal) if re.fullmatch(POSITION, before) else None
    if not sample:
        return None
    received, replay = sample["received_lsn"], sample["replay_lsn"]
    mode = sample["replication"]
    if mode != "streaming":
        parts = ["WAL 수신 끊김" if mode == "disconnected" else "WAL 적용 일시 중지"]
    elif replay and before != "-" and position(replay) > position(before):
        parts = [f"WAL 적용 {before} → {replay}"]
    else:
        parts = [f"WAL 수신 {received or '—'}", f"적용 {replay or '—'}"]
    if sample["pending_bytes"]:
        parts.append(f'대기 {sample["pending_bytes"]:,} B')
    last = sample["last_replayed_at"]
    if last:
        parts.append("최근 트랜잭션 " + last.astimezone(SEOUL).strftime("%H:%M:%S"))
    return " · ".join(parts)


def activity_line(line: LogLine, end: datetime, seconds: int) -> LogLine | None:
    if line.message.startswith("ALBPG_STATE "):
        return None
    if line.message.startswith("ALBPG_WAL "):
        text = wal_text(line.message)
        return line.model_copy(update={"message": text}) if text else None
    if line.message.startswith("ALBPG_SQL "):
        match = re.fullmatch(r"ALBPG_SQL (0|\d{13}) (.+)", line.message)
        if not match:
            return None
        timestamp = line.timestamp
        if match[1] != "0":
            executed = datetime.fromtimestamp(int(match[1]) / 1000, UTC)
            if not end - timedelta(seconds=seconds) <= executed <= end:
                return None
            timestamp = executed.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        # Telegraf에서 이스케이프한 인용 식별자만 복원한다.
        return line.model_copy(update={"timestamp": timestamp, "message": match[2].replace(r'\"', '"')})
    return line
