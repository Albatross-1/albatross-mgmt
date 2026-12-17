from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
import importlib.util
import json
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

    def test_preserve_transition_when_hiding_duplicates(self):
        records = [entry("INFO: no action. I am (db-a), the leader with the lock", stream="patroni.service"),
                   entry("PostgreSQL · Secondary → Primary"), entry("ALBPG_STATE primary 1 - - - -")]
        with patch("app.loki_logs.query_entries", return_value=(records, False)):
            logs, status = query_node_logs(None, NODE, "team", END, include_health=False)
            self.assertEqual(status.role, "primary")
            self.assertEqual([row.message for source in logs for row in source.lines], ["PostgreSQL · Secondary → Primary"])
            self.assertEqual(len(query_node_logs(None, NODE, "team", END, include_health=True)[0]), 2)


@skipUnless(importlib.util.find_spec("pglast"), "노드 수집기 테스트에는 pglast==6.17이 필요합니다.")
class CollectorTest(TestCase):
    def setUp(self):
        files = Path(__file__).resolve().parents[2] / "ansible/deployment/files"
        self.enterContext(patch.object(sys, "path", [str(files), *sys.path]))
        import postgres_sql
        import postgres_activity
        self.sql, self.reader = postgres_sql, postgres_activity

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
