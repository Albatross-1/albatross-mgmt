"""같은 호스트의 PostgreSQL에서 읽은 SQL과 WAL 관측값만 기존 Telegraf 저널로 전달한다."""
import time
from typing import NamedTuple, Optional

import psycopg

from postgres_log_reader import DIRECTORY, LogReader

SAMPLE_SECONDS = 10
# 접속 설정으로 계측값을 덮어쓰지 않는다. 수집기 자신의 SQL은 전송 직전에 걸러낸다.
STATUS = f"""
SELECT pg_is_in_recovery(), pg_last_wal_receive_lsn(), pg_last_wal_replay_lsn(),
       (extract(epoch FROM pg_last_xact_replay_timestamp()) * 1000)::bigint,
       EXISTS (SELECT 1 FROM pg_stat_wal_receiver WHERE status = 'streaming'),
       CASE WHEN pg_is_in_recovery() THEN pg_is_wal_replay_paused() ELSE false END,
       current_setting('logging_collector') = 'on' AND current_setting('log_destination') = 'jsonlog'
       AND current_setting('log_min_duration_statement') = '0'
       AND current_setting('log_directory') = '{DIRECTORY}'
"""


def sample():
    with psycopg.connect(host="/var/run/postgresql", dbname="postgres", user="postgres",
                         autocommit=True, connect_timeout=2, application_name="albatross_activity",
                         options="-c statement_timeout=2000") as conn:
        return conn.execute(STATUS).fetchone()


class Observation(NamedTuple):
    standby: bool
    received: Optional[str]
    applied: Optional[str]
    commit_ms: Optional[int]
    streaming: bool
    paused: bool
    logging: bool

    @property
    def mode(self):
        if not self.standby:
            return "-"
        if self.paused:
            return "paused"
        return "streaming" if self.streaming else "disconnected"

    @property
    def wal(self):
        # 승격 후에도 과거 복제 위치가 남아 있을 수 있어 Primary에는 보내지 않는다.
        if not self.standby:
            return "- - -"
        return f"{self.received or '-'} {self.applied or '-'} {self.commit_ms or '-'}"


def emit_state(previous, current, emit=print):
    """상태는 매번 전송하되 복제 기록은 역할·진행 상황이 바뀔 때만 남긴다."""
    state = Observation(*current)
    last = Observation(*previous) if previous else None
    role = "secondary" if state.standby else "primary"
    emit(f"ALBPG_STATE {role} {int(state.logging)} {state.mode} {state.wal}")
    if last and last.standby != state.standby:
        emit("PostgreSQL · Primary → Secondary" if state.standby else "PostgreSQL · Secondary → Primary")
    if state.standby and (not last or (last.mode, last.wal) != (state.mode, state.wal)):
        before = last.applied if last and last.standby and last.applied else "-"
        emit(f"ALBPG_WAL {state.mode} {state.wal} {before}")
    return state


def main():
    reader = LogReader()
    previous = None
    next_sample = 0
    while True:
        if time.monotonic() >= next_sample:
            try:
                previous = emit_state(previous, sample())
            except psycopg.Error:
                print("ALBPG_STATE unavailable 0 - - - -")
            next_sample = time.monotonic() + SAMPLE_SECONDS
        try:
            reader.poll()
        except OSError:
            print("PostgreSQL · 로그 경로 조회 실패")
            time.sleep(5)
        time.sleep(0.5)


if __name__ == "__main__":
    main()
