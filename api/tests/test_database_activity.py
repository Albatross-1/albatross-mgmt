from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
import json
import os
import re
from tempfile import TemporaryDirectory
import sys

from app.loki_logs import LokiEntry, latest_database, query_node_logs
from app.observations.postgres_activity import UNIT, activity_line, patroni_idle, wal_text
from app.service_logs import LogLine

END = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
WAL = "streaming 1/20 1/10 " + str(int(END.timestamp() * 1000))
NODE = SimpleNamespace(id="i-db", availability_zone="zone-c", role="db", name="any", state="running")


def entry(message, *, age=2, stream=UNIT):
    ns = int((END - timedelta(seconds=age)).timestamp() * 10**9)
    return LokiEntry(NODE.id, stream, {}, ns, message)


class PostgresLogsTest(TestCase):
    def test_newest_role_may_differ_from_inventory_and_expires(self):
        primary = entry("ALBPG_STATE primary 1 - - - -", age=10)
        recent = entry("ALBPG_STATE secondary 1 " + WAL)
        state = latest_database([primary, recent], END)
        self.assertEqual(state.role, "secondary")
        self.assertTrue(state.sql_logging)
        self.assertEqual(state.pending_bytes, 16)
        self.assertEqual(state.last_replayed_at, END)
        self.assertIsNone(latest_database([recent], END + timedelta(seconds=44)))
        unavailable = entry("ALBPG_STATE unavailable 0 - - - -", age=1)
        self.assertEqual(latest_database([recent, unavailable], END).role, "unavailable")

    def test_replay_is_not_a_second_execution(self):
        self.assertEqual(wal_text("ALBPG_WAL " + WAL + " 0/FFFF"),
                         "WAL 적용 0/FFFF → 1/10 · 대기 16 B · 최근 트랜잭션 21:00:00")
        self.assertIn("일시 중지", wal_text("ALBPG_WAL paused 0/13 0/13 - -"))
        self.assertIn("끊김", wal_text("ALBPG_WAL disconnected - - - -"))
        self.assertIsNone(wal_text("ALBPG_WAL streaming not-a-position 0/10 - -"))

    def test_hide_only_known_idle_lines(self):
        for message, role in [
            ("2026-12-17 21:00:00 INFO: no action. I am (node-a), the leader with the lock", "primary"),
            ("INFO: no action. I am (node-b), a secondary, and following a leader (node-a)", "secondary"),
            ("I am secondary", "secondary"),
        ]:
            self.assertEqual(patroni_idle("patroni.service", message), role)
            self.assertIsNone(patroni_idle(UNIT, message))
        for message in ["ERROR: I am leader", "promoted to leader", "no action. I am secondary but unhealthy"]:
            self.assertIsNone(patroni_idle("patroni.service", message))

    def test_sql_uses_db_timestamp_and_keeps_quotes(self):
        ms = int(END.timestamp() * 1000)
        line = LogLine(timestamp=None, message=f'ALBPG_SQL {ms} SELECT * FROM \\"user\\" WHERE id=$1')
        row = activity_line(line, END, 1800)
        self.assertEqual(row.timestamp, "2026-12-17T12:00:00.000Z")
        self.assertEqual(row.message, 'SELECT * FROM "user" WHERE id=$1')
        self.assertIsNone(activity_line(line, END + timedelta(hours=2), 1800))

    def test_limit_isolated_node_and_fallback(self):
        queries = []
        def read(url):
            params = parse_qs(urlparse(url).query)
            queries.append(params["query"][0])
            lines = (["ALBPG_SQL 0 SELECT $1"] * 200 if len(queries) == 1 else ["ALBPG_STATE secondary 0 " + WAL])
            return {"status": "success", "data": {"resultType": "streams", "result": [{
                "stream": {"collector": "albatross-telegraf", "instance_id": NODE.id, "unit": UNIT,
                           "project": "test", "az": NODE.availability_zone},
                "values": [[str(entry(line).ns + i), f'message="{line}" '] for i, line in enumerate(lines)]}]}}
        logs, status = query_node_logs(SimpleNamespace(get_json=read), NODE, "test", END, include_health=False)
        self.assertEqual(len(logs[0].lines), 200)
        self.assertEqual(logs[0].lines[-1].message, "SELECT $1")
        self.assertFalse(status.sql_logging)
        self.assertEqual(queries, ['{instance_id="i-db"}', '{instance_id="i-db"} |= "ALBPG_STATE "'])

    def test_idle_and_status_samples_do_not_consume_the_visible_log_limit(self):
        # 17분 전 쿼리 이후 상태 표본과 유휴 행으로 200줄이 채워졌다.
        history = [entry("ALBPG_SQL 0 SELECT $1", age=1020),
                   entry("ERROR: I am leader", age=1010, stream="patroni.service")]
        for n in range(100):
            history.append(entry("ALBPG_STATE primary 1 - - - -", age=10*n+1))
            history.append(entry("2026-12-17 21:00:00,127 INFO: no action. I am (p), the leader with the lock",
                                 age=10*n+2, stream="patroni.service"))

        def read(*args, pipeline, limit, **kwargs):
            excludes = [re.compile(json.loads(expr)) for expr in pipeline.split(" !~ ") if expr]
            visible = [item for item in history
                       if not any(expr.search(f'message="{item.raw}" ') for expr in excludes)]
            return sorted(visible, key=lambda row: row.ns)[-limit:], len(visible) >= limit

        with patch("app.loki_logs.query_entries", side_effect=read) as query:
            logs, status = query_node_logs(None, NODE, "team", END, include_health=False)
            self.assertEqual(query.call_count, 2)
            self.assertEqual(status.role, "primary")
            self.assertEqual({row.message for src in logs for row in src.lines}, {"SELECT $1", "ERROR: I am leader"})
            logs, _ = query_node_logs(None, NODE, "team", END, include_health=True)
            self.assertEqual(sum(len(src.lines) for src in logs), 102)

    def test_filtered_lookup_failure_preserves_visible_records_only(self):
        state = entry("ALBPG_STATE primary 1 - - - -")
        query = entry("ALBPG_SQL 0 SELECT $1")
        with patch("app.loki_logs.query_entries", side_effect=[(([state] * 199) + [query], True), ValueError()]):
            logs, _ = query_node_logs(None, NODE, "team", END, include_health=False)
            self.assertEqual([row.message for source in logs for row in source.lines], ["SELECT $1"])
        with patch("app.loki_logs.query_entries", side_effect=[([state] * 200, True), ValueError()]):
            with self.assertRaises(ValueError):
                query_node_logs(None, NODE, "team", END, include_health=False)

    def test_preserve_transition_when_hiding_duplicates(self):
        records = [entry("INFO: no action. I am (db-a), the leader with the lock", stream="patroni.service"),
                   entry("PostgreSQL · Secondary → Primary"), entry("ALBPG_STATE primary 1 - - - -")]
        with patch("app.loki_logs.query_entries", return_value=(records, False)):
            logs, status = query_node_logs(None, NODE, "team", END, include_health=False)
            self.assertEqual(status.role, "primary")
            self.assertEqual([row.message for source in logs for row in source.lines], ["PostgreSQL · Secondary → Primary"])
            self.assertEqual(len(query_node_logs(None, NODE, "team", END, include_health=True)[0]), 2)


class CollectorTest(TestCase):
    def setUp(self):
        files = Path(__file__).resolve().parents[2] / "ansible/deployment/files"
        self.enterContext(patch.object(sys, "path", [str(files), *sys.path]))
        import postgres_sql
        import postgres_activity
        import postgres_log_guard
        self.guard = postgres_log_guard
        self.sql, self.reader = postgres_sql, postgres_activity
        # 테스트를 실행하는 VM의 디스크 잔량이 수집기 경고를 유발하지 않게 한다.
        self.space = SimpleNamespace(f_blocks=100, f_bavail=90)
        self.enterContext(patch("postgres_log_reader.os.statvfs", return_value=self.space))

    def test_postgres_literals_parameters_comments_and_errors(self):
        query = """WITH inputs AS (SELECT '한글', E'hidden', $q$inside$q$, 182 /* ignore */, $1)
                   SELECT "column" FROM inputs WHERE key = $2 -- skip"""
        self.assertEqual(self.sql.safe_statement(query),
                         'WITH inputs AS (SELECT ?, ?, ?, ? , $1) SELECT "column" FROM inputs WHERE key = $2')
        self.assertIsNone(self.sql.sql_event({"application_name": "albatross_activity",
                                                "message": "duration: 1 ms  statement: SELECT pg_is_in_recovery()"}))
        self.assertNotIn("hidden", self.sql.safe_statement("CREATE ROLE account PASSWORD 'hidden'"))
        self.assertNotIn("oops", self.sql.safe_statement("SELECT 'oops"))
        self.assertIsNone(self.sql.sql_event({"message": "duration: 1 ms  bind <unnamed>: SELECT 1"}))
        event = self.sql.sql_event({"message": "duration: 1.21 ms  execute <unnamed>: SELECT $1",
                                    "timestamp": "2026-12-17 21:00:00.000 KST", "detail": "private"})
        self.assertEqual(event, f"ALBPG_SQL {int(END.timestamp()*1000)} SELECT $1")
        self.assertEqual(self.sql.sql_event({"message":"private", "error_severity":"ERROR",
                                              "state_code":"22012", "statement":"SELECT 1/0"}),
                         "ALBPG_SQL 0 ERROR 22012 · SELECT ?/?")

    def test_configuration_sql_never_discloses_unquoted_or_quoted_values(self):
        for statement in ["SET app.id TO sample_key", 'SET app.id = "sample_key"',
                          "SELECT 1; /* second */ SET LOCAL app.id = sample_key",
                          "ALTER ROLE demo SET app.id TO sample_key"]:
            with self.subTest(statement=statement):
                row = self.sql.sql_event({"message": "duration: 1 ms  statement: " + statement})
                self.assertNotIn("sample_key", row)
        self.assertEqual(self.sql.safe_statement("UPDATE items SET count=23"), "UPDATE items SET count=?")

    def test_audit_logs_do_not_drop_ddl_or_turn_start_into_success(self):
        # log_statement=ddl이면 완료 행에 SQL이 반복되지 않는다.
        def event(message):
            return self.sql.sql_event({"error_severity": "LOG", "message": message})
        self.assertEqual(event("statement: CREATE TABLE t AS SELECT 100"), "ALBPG_SQL 0 실행 시작 · CREATE TABLE t AS SELECT ?")
        self.assertEqual(event("execute <unnamed>: UPDATE t SET i=$1"), "ALBPG_SQL 0 실행 시작 · UPDATE t SET i=$1")
        self.assertIsNone(event("duration: 0.50 ms"))
        self.assertIsNone(event("bind <unnamed>: SELECT 1"))

    def test_reader_recovers_before_first_poll_and_between_restarts(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "activity-00.json"
            line = json.dumps({"message": "duration: 0.1 ms  statement: SELECT 'private'"}) + "\n"
            output = []
            path.write_text(line)
            self.reader.LogReader(root).poll(output.append)
            self.assertEqual(output, ["ALBPG_SQL 0 SELECT ?"])
            with path.open("a") as log:
                log.write(line)
            self.reader.LogReader(root).poll(output.append)
            self.reader.LogReader(root).poll(output.append)
            self.assertEqual(output, ["ALBPG_SQL 0 SELECT ?"] * 2)
            self.assertNotIn("private", (root / ".cursor").read_text())

    def test_idle_replica_sends_one_event_then_only_on_change(self):
        out = []
        t = (True, "0/2", "0/1", None, True, False, True)
        self.reader.emit_state(None, t, out.append)
        self.reader.emit_state(t, t, out.append)
        self.reader.emit_state(t, (True, "0/2", "0/2", 1797508800000, True, False, True), out.append)
        self.assertEqual(len([s for s in out if s.startswith("ALBPG_WAL")]), 2)
        self.assertIn("0/1 → 0/2", wal_text(out[-1]))
        self.reader.emit_state(t, (False, "0/2", "0/2", 1797508800000, False, False, True), out.append)
        self.assertEqual(out[-1], "PostgreSQL · Secondary → Primary")

    def test_reader_handles_split_lines_rotation_and_duplicate_polls(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            reader = self.reader.LogReader(directory)
            log = directory / "activity-59.json"
            event = json.dumps({"message": "duration: 0.21 ms  statement: INSERT INTO other VALUES ('private')"})
            output = []
            log.write_text(event[:-2])
            reader.poll(output.append)
            self.assertFalse(output)
            with log.open("a") as writer:
                writer.write(event[-2:] + "\n")
            reader.poll(output.append)
            reader.poll(output.append)
            (directory / "activity-00.json").write_text(event + "\n")
            reader.poll(output.append)
            self.assertEqual(output, ["ALBPG_SQL 0 INSERT INTO other VALUES (?)"] * 2)

    def test_reader_drains_backlog_before_removing_rotated_file(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "activity-10.json"
            path.write_text((json.dumps({"message": "duration: 0.1 ms  statement: SELECT 1"}) + "\n") * 1001)
            os.utime(path, (0, 0))
            (root / "activity-11.json").touch()
            unrelated = root / "audit.log"
            unrelated.touch()
            output = []
            self.reader.LogReader(root).poll(output.append)
            self.assertTrue(path.exists())
            self.reader.LogReader(root).poll(output.append)
            self.assertFalse(path.exists())
            self.assertTrue(unrelated.exists())
            self.assertEqual(output, ["ALBPG_SQL 0 SELECT ?"] * 1001)

    def test_warn_once_per_pressure_period(self):
        with TemporaryDirectory() as folder:
            output = []
            reader = self.reader.LogReader(Path(folder))
            for available in [19, 10, 60, 18]:
                self.space.f_bavail = available
                reader.poll(output.append)
            self.assertEqual(len(output), 2)
            self.assertIn("80%", output[0])

    def test_error_text_is_not_sql_even_if_it_starts_with_statement(self):
        fake = {"message": "statement: demo_private_value", "state_code": "P0001"}
        for severity in ["ERROR", "WARNING", "FATAL", "PANIC"]:
            result = self.sql.sql_event(dict(fake, error_severity=severity, statement="SELECT 1"))
            self.assertEqual(result, f"ALBPG_SQL 0 {severity} P0001 · SELECT ?")
        self.assertIsNone(self.sql.sql_event(dict(fake, error_severity="NOTICE")))
        self.assertIsNone(self.sql.sql_event(fake))

    def test_incomplete_rotated_tail_is_discarded_without_discarding_current_log(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            old, new = root / "activity-01.json", root / "activity-02.json"
            good = json.dumps({"message": "duration: 1 ms  statement: SELECT 1"})
            old.write_text(good + "\n" + "broken")
            os.utime(old, (0, 0))
            new.write_text(good[:-2])
            self.space.f_bavail = 5
            reader = self.reader.LogReader(root)
            output = []
            reader.poll(output.append)
            self.assertFalse(old.exists())
            self.assertTrue(new.exists())
            self.assertIn("불완전한 마지막 로그", output[-1])
            with new.open("a") as log:
                log.write(good[-2:] + "\n")
            reader.poll(output.append)
            self.assertEqual(output.count("ALBPG_SQL 0 SELECT ?"), 2)

    def test_boot_guard_removes_only_our_block_and_preserves_permissions(self):
        guard = self.guard
        original = b"postgresql:\n  parameters:\n    log_statement: ddl\n"
        block = guard.BEGIN + b"    log_directory: /var/log/albatrosspg\n" + guard.END
        tail = b"    log_timezone: Asia/Seoul\n"
        with TemporaryDirectory() as folder:
            path = Path(folder) / "patroni.yml"
            path.write_bytes(original + block + tail)
            path.chmod(0o640)
            link = path.with_suffix(".link")
            link.symlink_to(path)
            self.assertFalse(guard.disable_unmounted_logging(link))
            self.assertTrue(guard.disable_unmounted_logging(path))
            self.assertEqual(path.read_bytes(), original + tail)
            self.assertEqual(path.stat().st_mode & 0o777, 0o640)
            self.assertFalse(guard.disable_unmounted_logging(path))
            self.assertEqual(guard.without_managed_block(original + guard.BEGIN + tail), original + guard.BEGIN + tail)

    def test_boot_guard_requires_the_bounded_memory_mount(self):
        with patch.object(self.guard.subprocess, "run") as command:
            for response, ready in [(b"tmpfs 33554432", True), (b"ext4 33554432", False), (b"tmpfs 999", False)]:
                command.return_value = SimpleNamespace(returncode=0, stdout=response)
                self.assertEqual(self.guard.has_log_buffer(), ready)
            command.side_effect = OSError()
            self.assertFalse(self.guard.has_log_buffer())
