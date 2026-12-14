"""재구성한 Patroni 스택이 앱 DB를 한 번만, 앱 계정 소유로 복원하는지 확인한다."""

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
from contextlib import redirect_stdout
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from uuid import uuid4

import yaml
from psycopg.conninfo import conninfo_to_dict

DEPLOYMENT = Path(__file__).resolve().parents[2] / "ansible" / "deployment"
RESTORE = run_path(str(DEPLOYMENT / "files" / "postgres_recovery.py"))["restore_missing_database"]
TOOL = RESTORE.__globals__
REAL_RUN = TOOL["run"]
TEST_DSN = os.getenv("ALBATROSS_FAILOVER_TEST_DSN")
OLD_NODE, NEW_NODE = "i-" + "a" * 17, "i-" + "b" * 17
PASSWORD = "fixture-password"


class FakeS3:
    """AWS CLI 호출만 로컬 폴더로 바꾸고 나머지 명령은 넘긴다."""

    def __init__(self, root, fallback=None):
        self.root = root
        self.fallback = fallback or Mock(side_effect=AssertionError("Unexpected command"))
        self.calls = []
        self.error = None

    def add(self, *, project="qa-stack", database="albatross_app", created_at="2026-12-14T03:00:00+00:00",
            archive=b"dump", **changes):
        identity = uuid4().hex
        directory = self.root / "backups" / identity
        directory.mkdir(parents=True)
        (directory / "data.dump").write_bytes(archive)
        (directory / "manifest.json").write_text(json.dumps({
            "schema": 1, "project": project, "source_instance_id": OLD_NODE, "database": database,
            "backup_id": identity, "server_version_num": 160000, "created_at": created_at,
            "archive_sha256": hashlib.sha256(archive).hexdigest(), "archive_bytes": len(archive), **changes,
        }))
        return identity

    def path(self, value):
        return self.root / value.split("/", 3)[3] if value.startswith("s3://") else Path(value)

    def run(self, *args, **options):
        if args[0] != "aws":
            return self.fallback(*args, **options)
        self.calls.append(args)
        if self.error:
            raise subprocess.CalledProcessError(254, args, stderr=f"An error occurred ({self.error}) when calling S3")
        if args[1:3] == ("s3api", "list-objects-v2"):
            keys = [path.relative_to(self.root).as_posix() for path in self.root.glob("backups/*/*")]
            return json.dumps(sorted(keys) or None)
        source, destination = self.path(args[3]), self.path(args[4])
        if "--recursive" in args:
            for path in source.glob("*/manifest.json"):
                target = destination / path.parent.name / path.name
                target.parent.mkdir(parents=True)
                shutil.copy2(path, target)
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
        return ""


def arguments(**changes):
    return SimpleNamespace(**{
        "region": "ap-northeast-2", "bucket": "fixture-bucket", "project": "qa-stack", "database": "albatross_app",
        "role": "albatross_app", "instance_id": NEW_NODE, "backup_id": None, "patroni_address": "10.0.0.1", **changes,
    })


class BackupSelectionTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.s3 = FakeS3(self.root / "s3")
        self.work = self.root / "work"
        self.work.mkdir()
        self.sql = Mock(return_value="")
        replaced = patch.dict(TOOL, run=self.s3.run, sql=self.sql, patroni_primary=Mock(return_value=True))
        replaced.start()
        self.addCleanup(replaced.stop)

    def select(self):
        return TOOL["latest_project_backup"]("region", "fixture-bucket", "qa-stack", "albatross_app", self.work)

    def test_selects_the_newest_backup_by_project_and_database_without_the_current_instance(self):
        self.s3.add(created_at="2026-12-12T03:00:00+00:00")
        # 한국 시간으로 적힌 값도 같은 기준으로 비교한다.
        newest = self.s3.add(created_at="2026-12-14T09:00:00+09:00", source_instance_id="i-" + "c" * 17)
        self.s3.add(created_at="2026-12-13T23:00:00+00:00")
        self.s3.add(project="other-stack", created_at="2026-12-15T03:00:00+00:00")
        self.s3.add(database="other_app", created_at="2026-12-15T03:00:00+00:00")
        # 업로드가 끝나지 않은 덤프에는 확인 파일이 없다.
        unfinished = self.s3.root / "backups" / uuid4().hex
        unfinished.mkdir()
        (unfinished / "data.dump").write_bytes(b"partial")

        manifest, ignored = self.select()

        self.assertEqual((manifest["backup_id"], ignored), (newest, 2))

    def test_backup_without_a_recorded_time_is_older_than_any_dated_backup(self):
        undated = self.s3.add(created_at=None)
        self.assertEqual(self.select()[0]["backup_id"], undated)
        shutil.rmtree(self.work)
        self.work.mkdir()
        dated = self.s3.add(created_at="2020-01-01T00:00:00+00:00")
        self.assertEqual(self.select()[0]["backup_id"], dated)

    def test_damaged_manifest_stops_instead_of_silently_using_an_older_backup(self):
        self.s3.add()
        for changes in ({"schema": 2}, {"backup_id": "0" * 32}, {"created_at": "2026-12-14T03:00:00"}):
            with self.subTest(changes=changes):
                broken = self.s3.add(**changes)
                with self.assertRaisesRegex(ValueError, broken):
                    self.select()
                shutil.rmtree(self.s3.root / "backups" / broken)
                shutil.rmtree(self.work)
                self.work.mkdir()

    def test_first_deployment_without_a_backup_keeps_the_empty_database_path(self):
        self.assertEqual(RESTORE(arguments(), self.work, PASSWORD), {"status": "no_backup", "ignored_backups": 0})
        self.assertFalse(any("CREATE" in call.args[1] for call in self.sql.call_args_list))

    def test_existing_database_is_never_replaced_even_when_a_backup_id_is_given(self):
        identity = self.s3.add()
        self.sql.return_value = "1"
        for selected in (None, identity):
            with self.subTest(backup_id=selected):
                self.assertEqual(RESTORE(arguments(backup_id=selected), self.work, PASSWORD),
                                 {"status": "database_exists"})
        self.assertEqual(self.s3.calls, [])
        self.assertTrue(all(call.args[1].startswith("SELECT 1 FROM pg_database") for call in self.sql.call_args_list))

    def test_standby_and_s3_errors_stop_before_changing_the_database(self):
        self.s3.add()
        with patch.dict(TOOL, patroni_primary=Mock(return_value=False)), self.assertRaises(ValueError):
            RESTORE(arguments(), self.work, PASSWORD)
        self.sql.assert_not_called()
        self.s3.error = "AccessDenied"
        with self.assertRaises(subprocess.CalledProcessError):
            RESTORE(arguments(), self.work, PASSWORD)
        self.assertEqual(self.sql.call_count, 1)

    def test_command_reports_a_reason_without_command_output_or_credentials(self):
        command = ["tool", "restore-missing", "--bucket", "fixture-bucket", "--region", "ap-northeast-2",
                   "--project", "qa-stack", "--instance-id", NEW_NODE, "--database", "albatross_app",
                   "--role", "albatross_app", "--patroni-address", "10.0.0.1"]
        denied = subprocess.CalledProcessError(254, ("aws", "s3api"), stderr="An error occurred (AccessDenied) when")
        statement = subprocess.CalledProcessError(3, ("psql", "-X"), stderr=f"LINE 1: PASSWORD '{PASSWORD}'")
        for error, reason in ((denied, "AccessDenied"), (statement, "psql 실행 실패 (종료 코드 3)"),
                              (ValueError("확인 필요"), "확인 필요")):
            with self.subTest(reason=reason), patch.dict(os.environ, ALBATROSS_DB_PASSWORD=PASSWORD), \
                    patch.dict(TOOL, verify_instance=Mock(), restore_missing_database=Mock(side_effect=error)), \
                    patch("sys.argv", command), redirect_stdout(io.StringIO()) as output:
                with self.assertRaises(SystemExit) as stopped:
                    TOOL["main"]()
                result = json.loads(output.getvalue())
                self.assertEqual((stopped.exception.code, result["status"]), (1, "failed"))
                self.assertIn(reason, result["reason"])
                self.assertNotIn(PASSWORD, output.getvalue())


class DeploymentOrderTests(TestCase):
    def test_only_the_patroni_writer_restores_before_the_empty_database_is_created(self):
        play, = yaml.safe_load((DEPLOYMENT / "deploy-patroni-app-db.yml").read_text(encoding="utf-8"))
        self.assertEqual(play["hosts"], "{{ 'db:db_standby' if groups.get('db_standby') else 'db:!db' }}")
        roles = [task for task in play["tasks"] if "ansible.builtin.include_role" in task]
        self.assertEqual([task["ansible.builtin.include_role"]["tasks_from"] for task in roles],
                         ["restore.yml", "application.yml"])
        self.assertIn("inventory_hostname in groups['albatross_patroni_writer']", roles[0]["when"])
        self.assertIn("backup_bucket | default('') | length > 0", roles[0]["when"])

    def test_single_database_role_does_not_restore(self):
        tasks = yaml.safe_load((DEPLOYMENT / "roles/example_db/tasks/main.yml").read_text(encoding="utf-8"))
        self.assertEqual([task["ansible.builtin.import_tasks"] for task in tasks],
                         ["install.yml", "configure.yml", "application.yml"])


def pg_major(tool):
    if not shutil.which(tool):
        return 0
    return int(re.search(r"(\d+)", subprocess.check_output([tool, "--version"], text=True)).group(1))


@skipUnless(TEST_DSN and shutil.which("psql"), "Requires an isolated PostgreSQL test server and psql")
class RestoredOwnershipTests(TestCase):
    def setUp(self):
        info = conninfo_to_dict(TEST_DSN)
        environment = patch.dict(os.environ, {
            "PGHOST": info["host"], "PGPORT": str(info.get("port", 5432)), "PGUSER": info["user"],
            "PGPASSWORD": info.get("password", ""),
        })
        environment.start()
        self.addCleanup(environment.stop)
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.sql = TOOL["sql"]
        suffix = uuid4().hex[:10]
        self.role, self.database = "qa_app_" + suffix, "qa_db_" + suffix
        self.addCleanup(self.drop)

    def drop(self):
        self.sql("postgres", f'DROP DATABASE IF EXISTS "{self.database}"')
        self.sql("postgres", f'DROP ROLE IF EXISTS "{self.role}"')

    def create(self):
        TOOL["initialize_application"](self.database, self.role, PASSWORD, True)
        self.sql(self.database, f"""
SET ROLE "{self.role}";
CREATE TABLE "user" (id integer PRIMARY KEY, email text UNIQUE NOT NULL, hashed_password text NOT NULL);
CREATE TABLE item (id serial PRIMARY KEY, title text NOT NULL, owner_id integer NOT NULL REFERENCES "user"(id));
CREATE SCHEMA audit CREATE TABLE audit.entry (id bigserial PRIMARY KEY);
INSERT INTO "user" VALUES (1, 'qa@example.com', 'fixture-hash');
INSERT INTO item (title, owner_id) VALUES ('kept item', 1);
""")

    def test_reports_objects_the_application_role_does_not_own_or_cannot_use(self):
        self.create()
        check = TOOL["verify_ownership"]
        check(self.database, self.role)
        for change, undo, problem in (
            ("ALTER TABLE item OWNER TO CURRENT_USER", f'ALTER TABLE item OWNER TO "{self.role}"', "table public.item"),
            ("ALTER SCHEMA audit OWNER TO CURRENT_USER", f'ALTER SCHEMA audit OWNER TO "{self.role}"', "schema audit"),
            (f'REVOKE UPDATE ON "user" FROM "{self.role}"', f'GRANT UPDATE ON "user" TO "{self.role}"', "table public.user"),
            (f'REVOKE USAGE ON SEQUENCE item_id_seq FROM "{self.role}"',
             f'GRANT USAGE ON SEQUENCE item_id_seq TO "{self.role}"', "sequence public.item_id_seq"),
            (f'ALTER DATABASE "{self.database}" OWNER TO CURRENT_USER',
             f'ALTER DATABASE "{self.database}" OWNER TO "{self.role}"', f"database {self.database}"),
        ):
            with self.subTest(problem=problem):
                self.sql(self.database, change)
                with self.assertRaisesRegex(ValueError, problem):
                    check(self.database, self.role)
                self.sql(self.database, undo)
                check(self.database, self.role)

    def test_recreated_server_restores_accounts_and_items_once_for_the_application_role(self):
        server = int(self.sql("postgres", "SHOW server_version_num")) // 10000
        if min(pg_major("pg_dump"), pg_major("pg_restore")) < server:
            self.skipTest("pg_dump and pg_restore must not be older than the test server")
        self.create()
        # 원본에 다른 소유자의 객체가 섞여 있어도 복원 결과는 앱 계정 소유여야 한다.
        self.sql(self.database, "CREATE TABLE maintenance (id serial PRIMARY KEY)")
        s3 = FakeS3(self.root / "s3", REAL_RUN)
        first = self.root / "backup"
        first.mkdir()
        archive, manifest = TOOL["build_backup"](first, "qa-stack", OLD_NODE, self.database, uuid4().hex)
        target = s3.root / "backups" / manifest["backup_id"]
        target.mkdir(parents=True)
        shutil.copy2(archive, target / "data.dump")
        (target / "manifest.json").write_text(json.dumps(manifest))
        self.drop()
        args = arguments(database=self.database, role=self.role)

        def restore(**primary):
            with TemporaryDirectory(dir=self.root) as work, \
                    patch.dict(TOOL, run=s3.run, patroni_primary=Mock(**primary)):
                return RESTORE(args, Path(work), PASSWORD)

        def databases():
            return self.sql("postgres", "SELECT count(*) FROM pg_database "
                            f"WHERE datname = '{self.database}' OR datname LIKE 'albatross_restore_%'")

        # 이름을 바꾸기 직전에 Primary 역할을 잃으면 임시 DB도 남기지 않는다.
        with self.assertRaises(ValueError):
            restore(side_effect=[True, False])
        self.assertEqual(databases(), "0")

        result = restore(return_value=True)

        self.assertEqual((result["status"], result["backup_id"]), ("restored", manifest["backup_id"]))
        self.assertTrue((s3.root / "receipts" / NEW_NODE / f"{manifest['backup_id']}.json").is_file())
        TOOL["verify_ownership"](self.database, self.role)
        application = {"PGUSER": self.role, "PGPASSWORD": PASSWORD}
        self.assertEqual(self.sql(self.database, 'SELECT email, hashed_password, title FROM "user" JOIN item '
                                  'ON owner_id = "user".id', application), "qa@example.com|fixture-hash|kept item")
        # 시퀀스와 스키마 권한까지 있어야 앱의 쓰기와 이후 마이그레이션이 된다.
        self.sql(self.database, """
INSERT INTO item (title, owner_id) VALUES ('new item', 1);
ALTER TABLE item ADD COLUMN note text;
CREATE TABLE later_migration (id integer);
""", application)

        self.assertEqual(restore(return_value=True), {"status": "database_exists"})
        self.assertEqual(self.sql(self.database, "SELECT count(*) FROM item", application), "2")
