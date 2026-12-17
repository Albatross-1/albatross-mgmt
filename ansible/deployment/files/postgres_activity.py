"""같은 호스트의 PostgreSQL에서 읽은 SQL과 WAL 관측값만 기존 Telegraf 저널로 전달한다."""
import json
import re
import time
from pathlib import Path

import psycopg

from postgres_sql import sql_event

DIRECTORY = Path("/var/lib/albatross-patroni/activity")
MANAGED = re.compile(r"activity-\d{2}\.(json|log)")
SAMPLE_SECONDS = 10
MAX_LINE = 256 * 1024
# 접속 설정으로 계측값을 덮어쓰지 않는다. 수집기 자신의 SQL은 전송 직전에 걸러낸다.
STATUS = """
SELECT pg_is_in_recovery(), pg_last_wal_receive_lsn(), pg_last_wal_replay_lsn(),
       (extract(epoch FROM pg_last_xact_replay_timestamp()) * 1000)::bigint,
       EXISTS (SELECT 1 FROM pg_stat_wal_receiver WHERE status = 'streaming'),
       CASE WHEN pg_is_in_recovery() THEN pg_is_wal_replay_paused() ELSE false END,
       current_setting('logging_collector') = 'on' AND current_setting('log_destination') = 'jsonlog'
       AND current_setting('log_min_duration_statement') = '0'
       AND current_setting('log_directory') = '/var/lib/albatross-patroni/activity'
"""


def sample():
    with psycopg.connect(host="/var/run/postgresql", dbname="postgres", user="postgres",
                         autocommit=True, connect_timeout=2, application_name="albatross_activity",
                         options="-c statement_timeout=2000") as conn:
        return conn.execute(STATUS).fetchone()


def emit_state(previous, current, emit=print):
    standby, received, applied, commit_ms, streaming, paused, logging = current
    role = "secondary" if standby else "primary"
    mode = ("paused" if paused else "streaming" if streaming else "disconnected") if standby else "-"
    # 역할 전환 뒤에도 과거 복제 위치가 남아 있을 수 있어 Primary에는 보내지 않는다.
    wal = f"{received or '-'} {applied or '-'} {commit_ms or '-'}" if standby else "- - -"
    emit(f"ALBPG_STATE {role} {int(logging)} {mode} {wal}")
    if previous and previous[0] != standby:
        emit("PostgreSQL · Primary → Secondary" if standby else "PostgreSQL · Secondary → Primary")
    if standby and (not previous or current[:6] != previous[:6]):
        # 마지막으로 관측한 적용 위치도 전송해 두 표본 사이의 실제 이동을 보여준다.
        before = previous[2] if previous and previous[0] and previous[2] else "-"
        emit(f"ALBPG_WAL {mode} {wal} {before}")
    return current


class LogReader:
    """회전한 파일의 마지막 행까지 읽고, 미완성 행은 다음 수집 때 이어 읽는다."""
    def __init__(self, directory=DIRECTORY):
        self.directory = directory
        # 서비스 재시작 때 이미 전송한 구간은 재생하지 않는다.
        self.offsets = {p: p.stat().st_size for p in directory.glob("activity-??.json")
                        if MANAGED.fullmatch(p.name) and p.is_file() and not p.is_symlink()}
        self.oversize = set()

    def poll(self, emit=print):
        paths = sorted(p for p in self.directory.iterdir()
                       if MANAGED.fullmatch(p.name) and p.is_file() and not p.is_symlink())
        paths.sort(key=lambda p: p.stat().st_mtime)
        for path in paths:
            stat = path.stat()
            # 현재 로그와 최근 2분은 남긴다. 이 수집기의 전용 파일 외에는 변경하지 않는다.
            if stat.st_mtime < time.time() - 120 and path.stem != paths[-1].stem:
                path.unlink(missing_ok=True)
                self.offsets.pop(path, None)
                self.oversize.discard(path)
                continue
            if path.suffix != ".json":
                continue
            offset = self.offsets.get(path, 0)
            if offset == stat.st_size:
                continue
            with path.open("rb") as source:
                source.seek(offset if offset <= stat.st_size else 0)
                for _ in range(1000):
                    data = source.readline(MAX_LINE)
                    if not data:
                        break
                    if not data.endswith(b"\n"):
                        if len(data) < MAX_LINE:
                            break
                        self.oversize.add(path)
                        self.offsets[path] = source.tell()
                        continue
                    self.offsets[path] = source.tell()
                    if path in self.oversize:
                        self.oversize.remove(path)
                        emit("PostgreSQL · 긴 로그 한 건 생략")
                        continue
                    try:
                        text = sql_event(json.loads(data))
                    except (ValueError, RecursionError):
                        text = "PostgreSQL · 로그 한 건 해석 불가"
                    if text:
                        emit(text)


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
