import importlib.util
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from app.ansible_workflow import (
    PLAYBOOKS, ROLE_NAMES, SUPPORT_FILES, DeploymentStore, WorkflowError, checkout_source, deployment_source,
    digest, pinned_source,
)

LEGACY_MONITORING_FILES = (
    "deploy-observability.yml", "files/service_health.py",
    "templates/telegraf.conf.j2", "templates/telegraf.service.j2",
)
REPO = Path(__file__).resolve().parents[2]
DEPLOYMENT = REPO / "ansible/deployment"


class DeploymentSourceTests(unittest.TestCase):
    def test_worker_sources_include_all_deployment_files(self):
        # Syntax checks don't open runtime src files or dynamic task includes.
        # Compare the full deployment tree independently of the worker allowlist.
        expected = {
            path.relative_to(DEPLOYMENT).as_posix()
            for path in DEPLOYMENT.rglob("*")
            if path.is_file()
            and path != DEPLOYMENT / "README.md"
            and not any(part.startswith(".") or part == "__pycache__"
                        for part in path.relative_to(DEPLOYMENT).parts)
        }
        for snapshot in (deployment_source, checkout_source):
            with self.subTest(snapshot=snapshot.__name__):
                self.assertEqual(expected - snapshot(DEPLOYMENT).keys(), set())

    @unittest.skipUnless(sys.platform == "linux" and shutil.which("ansible-playbook"),
                         "Requires the Linux worker and ansible-playbook (ops dependency group)")
    def test_materialized_worker_sources_pass_syntax_check(self):
        script = REPO / "deploy/scripts/ansible-web-worker.py"
        spec = importlib.util.spec_from_file_location("ansible_web_worker", script)
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        for snapshot in (deployment_source, checkout_source):
            with self.subTest(snapshot=snapshot.__name__), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = root / "source"
                worker.materialize(source, snapshot(DEPLOYMENT))
                config = root / "ansible.cfg"
                config.touch()
                result = subprocess.run(
                    ["ansible-playbook", "-i", "localhost,", "--syntax-check", "deploy.yml"],
                    cwd=source, capture_output=True, text=True, timeout=60,
                    env={**os.environ, "ANSIBLE_CONFIG": str(config), "ANSIBLE_LOCAL_TEMP": str(root / "tmp")},
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which("ansible-playbook"), "Requires the ops dependency group")
    def test_legacy_patroni_logging_is_idempotent_and_preserves_audit_policy(self):
        # 구버전에서 누락된 log_timezone과 운영자가 지정한 CCE 감사 정책을 함께 재현한다.
        import yaml
        tasks = DEPLOYMENT / "tasks"
        prepare = yaml.safe_load((tasks / "postgres-activity.yml").read_text())
        checks = [task for task in prepare[1]["block"]
                  if "ansible.builtin.assert" in task or "ansible.builtin.slurp" in task]
        logging = yaml.safe_load((tasks / "postgres-logging.yml").read_text())
        self.assertEqual(len(checks), 2)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / "patroni.yml"
            config.write_text("postgresql:\n  data_dir: /var/lib/albatross-patroni/data\n  parameters:\n"
                              "    unix_socket_directories: /var/run/postgresql\n    log_statement: ddl\n")
            # 이 테스트에서 만질 수 있는 경로는 임시 파일 하나뿐이다.
            actions = checks + logging
            for task in actions:
                op, = [name for name in task if name.startswith("ansible.builtin.")]
                self.assertIn(op, {"ansible.builtin.assert", "ansible.builtin.slurp",
                                   "ansible.builtin.lineinfile", "ansible.builtin.blockinfile"})
                if op == "ansible.builtin.assert":
                    continue
                key = "src" if op.endswith(".slurp") else "path"
                self.assertEqual(task[op][key], "/etc/albatross/db-ha/patroni.yml")
                task[op][key] = str(config)
            play = [{"hosts": "localhost", "connection": "local", "gather_facts": False,
                     "become": False, "tasks": actions}]
            (root / "check.yml").write_text(yaml.safe_dump(play))
            (root / "ansible.cfg").touch()
            for _ in range(2):
                result = subprocess.run(
                    ["ansible-playbook", "-i", "localhost,", "check.yml"], cwd=root,
                    capture_output=True, text=True, timeout=60,
                    env={**os.environ, "ANSIBLE_CONFIG": str(root / "ansible.cfg"),
                         "ANSIBLE_LOCAL_TEMP": str(root / "tmp"), "ANSIBLE_NOCOLOR": "1"},
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("changed=0", result.stdout)
            settings = yaml.safe_load(config.read_text())["postgresql"]["parameters"]
            self.assertEqual(settings["log_timezone"], "Asia/Seoul")
            self.assertEqual(settings["log_statement"], "ddl")
            self.assertEqual(settings["log_destination"], "jsonlog")
            self.assertEqual(settings["log_directory"], "/var/log/albatrosspg")


class DeploymentStoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)

    def test_latest_deployment_is_stack_scoped_and_bounds_the_history_count(self):
        store = DeploymentStore(self.path)
        self.assertEqual(store.latest_deployment("amazon"), ([], 0))
        for index in range(21):
            run = store.submit("amazon", str(uuid4()), "a" * 64, None)
            store.claim_deployment("amazon")
            store.record(run["run_id"], "deployment", "succeeded", "verified", finished="succeeded")
            latest, count = store.latest_deployment("amazon")
            self.assertEqual(latest, [store.deployments("amazon", run["run_id"])])
            self.assertEqual(count, min(index, 19))
        other = store.submit("ubuntu", str(uuid4()), "b" * 64, None)
        self.assertEqual(store.latest_deployment("ubuntu"), ([other], 0))
        history = store.deployments("amazon")
        self.assertEqual(len(history), 20)
        self.assertEqual(store.latest_deployment("amazon"), (history[:1], 19))

    def test_same_key_is_claimed_once_and_replays_across_source_versions(self):
        store = DeploymentStore(self.path)
        key = str(uuid4())
        with ThreadPoolExecutor(max_workers=4) as pool:
            runs = list(pool.map(lambda _: store.submit("amazon", key, "a" * 64, None), range(8)))
        run_id = runs[0]["run_id"]
        self.assertEqual({run["run_id"] for run in runs}, {run_id})
        replay = store.submit("amazon", key, "b" * 64, None)
        self.assertEqual((replay["run_id"], replay["source_revision"]), (run_id, "a" * 64))
        with self.assertRaisesRegex(WorkflowError, "idempotency_conflict"):
            store.submit("amazon", key, "b" * 64, run_id)
        with self.assertRaisesRegex(WorkflowError, "deployment_busy"):
            store.submit("amazon", str(uuid4()), "b" * 64, None)
        self.assertIsNone(store.claim_deployment("ubuntu"))
        self.assertEqual(store.claim_deployment("amazon")["run_id"], run_id)
        self.assertIsNone(store.claim_deployment("amazon"))

        store.interrupted()
        with self.assertRaisesRegex(WorkflowError, "invalid_retry"):
            store.submit("ubuntu", str(uuid4()), "b" * 64, run_id)
        retry = store.submit("amazon", str(uuid4()), "b" * 64, run_id)
        self.assertNotEqual(retry["run_id"], run_id)
        self.assertEqual((retry["retry_of"], retry["source_revision"]), (run_id, "b" * 64))

    def test_preexisting_approval_history_is_preserved(self):
        path = self.path / "workspace.sqlite3"
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("""CREATE TABLE deployments (
                id TEXT PRIMARY KEY, stack TEXT NOT NULL, request TEXT NOT NULL, revision TEXT NOT NULL,
                retry_of TEXT, status TEXT NOT NULL, started TEXT NOT NULL, updated TEXT NOT NULL,
                events TEXT NOT NULL DEFAULT '[]', vpc TEXT, vpn TEXT, UNIQUE(stack, request)
            )""")
            connection.execute("""INSERT INTO deployments (id, stack, request, revision, status, started, updated)
                                  VALUES ('old', 'ubuntu', 'old-request', ?, 'failed', 'start', 'end')""", ("a" * 64,))
            connection.execute("CREATE TABLE versions (old_row TEXT)")
            connection.execute("INSERT INTO versions VALUES ('preserved')")
        store = DeploymentStore(self.path)
        historical = store.deployments("ubuntu", "old")
        self.assertEqual((historical["source_revision"], historical["source_kind"]), ("a" * 64, "approved"))
        self.assertEqual(store.submit("ubuntu", str(uuid4()), "b" * 64, "old")["source_kind"], "release")
        with closing(sqlite3.connect(path)) as connection:
            self.assertEqual(connection.execute("SELECT old_row FROM versions").fetchone(), ("preserved",))

    def test_release_pin_covers_role_variables_and_trusted_probes(self):
        names = (*PLAYBOOKS, *SUPPORT_FILES, *LEGACY_MONITORING_FILES,
                 *(f"roles/{role}/tasks/main.yml" for role in ROLE_NAMES))
        for name in names:
            path = self.path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# release content\n", encoding="utf-8")
        values = self.path / "roles/example_db/vars/Amazon.yml"
        values.parent.mkdir()
        values.write_text("packages: [postgresql15]\n", encoding="utf-8")
        snapshot = deployment_source(self.path)
        revision = digest(snapshot)
        self.assertEqual(pinned_source(self.path, revision), snapshot)
        self.assertIn("roles/example_db/vars/Amazon.yml", snapshot)
        self.assertTrue(set(LEGACY_MONITORING_FILES).issubset(snapshot))
        values.write_text("packages: [postgresql]\n", encoding="utf-8")
        with self.assertRaisesRegex(WorkflowError, "source_changed"):
            pinned_source(self.path, revision)

    def test_release_accepts_monitoring_installed_by_terraform(self):
        names = set((*PLAYBOOKS, *SUPPORT_FILES, *(f"roles/{role}/tasks/main.yml" for role in ROLE_NAMES)))
        names.difference_update(LEGACY_MONITORING_FILES)
        names.add("tasks/prepare-debian-repositories.yml")
        files = dict.fromkeys(names, "# release content\n")
        for name, content in files.items():
            path = self.path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

        revision = digest(files)
        self.assertEqual(pinned_source(self.path, revision), files)

        (self.path / "tasks/prepare-debian-repositories.yml").write_text("# edited repositories\n", encoding="utf-8")
        with self.assertRaisesRegex(WorkflowError, "source_changed"):
            pinned_source(self.path, revision)

    def test_uncommitted_checkout_files_are_frozen_for_the_queued_worker(self):
        root = self.path.resolve()
        (root / "deploy.yml").write_text("# current checkout\n", encoding="utf-8")
        role = root / "roles/monitoring/tasks/main.yml"
        role.parent.mkdir(parents=True)
        role.write_text("# first edit\n", encoding="utf-8", newline="\n")
        (root / "inventory.yml").write_text("exclude this", encoding="utf-8")
        store = DeploymentStore(root)
        source = checkout_source(root)
        self.assertNotIn("inventory.yml", source)
        key = str(uuid4())
        result = store.submit("amazon", key, digest(source), None, source_files=source)
        self.assertNotIn("source_files", result)
        role.write_text("# later edit\n", encoding="utf-8", newline="\n")
        edited = checkout_source(root)
        self.assertNotEqual(digest(source), digest(edited))
        self.assertEqual(store.submit("amazon", key, digest(edited), None, source_files=edited), result)
        claimed = store.claim_deployment("amazon")
        self.assertEqual(claimed["source_files"]["roles/monitoring/tasks/main.yml"], "# first edit\n")
        store.record(result["run_id"], "deployment", "succeeded", "verified", finished="succeeded")
        with store.transaction() as connection:
            self.assertIsNone(connection.execute("SELECT source_files FROM deployments").fetchone()[0])
