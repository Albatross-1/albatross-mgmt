import hashlib
import importlib.util
import json
import os
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError

from app import ansible_api
from app.ansible_workflow import DeploymentStore, WorkflowError
from app.deployments import releases


class AppDeliveryTest(TestCase):
    def setUp(self):
        self.store = DeploymentStore(self.enterContext(TemporaryDirectory()))
        self.stack = SimpleNamespace(stack_id="one")
        self.vpc = "vpc-01234567"
        self.source = SimpleNamespace(vpc_id=self.vpc)
        self.runner = Mock()
        self.runner.reserve.side_effect = nullcontext
        self.enterContext(patch.multiple(
            releases, selected_stack=lambda name: SimpleNamespace(stack_id=name),
            resolve_source=lambda _: self.source, load_runner=lambda _: self.runner,
            demo_active=lambda _: False, terraform_state=lambda _: SimpleNamespace(digest="state")))
        self.store.observe("one", "state", self.vpc, "running", "services_observed")

    def policy(self, operation="enable", version=0, role="web"):
        releases.set_policy(self.store, "one", self.vpc, role, version, operation, "state")

    def view(self):
        return releases.release_view(self.store, "one", self.vpc)

    def poll(self, commit):
        with patch.object(releases, "published_revision", return_value=commit) as lookup:
            releases.reconcile(self.store, {})
            return lookup.call_count

    def finish(self, status="succeeded"):
        run = self.store.claim_deployment("one")
        self.assertEqual(run["source_kind"], "app")
        self.store.record(run["run_id"], "deployment", status, "release_" + status, finished=status)
        return run

    def test_release_must_match_main(self):
        with patch.object(releases.subprocess, "run") as run:
            sha = "a" * 40
            run.return_value.stdout = sha + " refs/heads/main\n" + "b" * 40 + " refs/tags/albatross-build-" + sha
            self.assertIsNone(releases.published_revision("web"))
            run.return_value.stdout = run.return_value.stdout.replace("b" * 40, sha)
            self.assertEqual(releases.published_revision("api"), sha)

    def test_default_on_only_after_running_and_respects_explicit_disable(self):
        other = "vpc-76543210"
        self.assertTrue(all(role["enabled"] for role in releases.release_view(self.store, "one", other)["apps"]))
        for state in ("absent", "unknown", "stopped"):
            self.store.observe("one", "state", other, state, "services_observed")
            with self.store.transaction() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM app_releases WHERE vpc=?", (other,)).fetchone()[0], 0)
        releases.set_policy(self.store, "one", other, "api", 0, "disable")
        self.store.observe("one", "state", other, "running", "services_observed")
        self.store.observe("one", "state", other, "running", "services_observed")
        policies = releases.release_view(self.store, "one", other)["apps"]
        self.assertEqual([(p["role"], p["enabled"], p["version"]) for p in policies],
                         [("web", True, 0), ("api", False, 1)])
        self.assertTrue(all(role["enabled"] for role in self.view()["apps"]))
        self.source.vpc_id = other
        self.poll("a" * 40)
        job = self.finish()
        self.assertEqual((job["action"], job["vpc_id"]), ("update_web", other))
        self.poll("a" * 40)
        self.assertIsNone(self.store.active("one"))

    def test_default_scope_and_build_pending(self):
        self.assertEqual(self.poll(None), 2)
        self.policy("disable")
        self.assertEqual(self.poll(None), 1)
        self.assertIsNone(self.store.active("one"))
        self.assertEqual(self.view()["apps"][1]["reason"], "release_building")
        self.source.vpc_id = "vpc-98765432"
        self.poll("a" * 40)
        self.assertIsNone(self.store.active("one"))
        self.assertTrue(releases.release_view(self.store, "one", self.source.vpc_id)["apps"][1]["enabled"])
        self.source.vpc_id = self.vpc
        self.store.observe("one", "state", self.vpc, "stopped", "services_observed")
        self.poll("a" * 40)
        self.assertFalse(self.view()["history"])
        self.store.observe("one", "state", self.vpc, "running", "services_observed")
        self.poll("a" * 40)
        self.assertEqual(self.finish()["action"], "update_api")

    def test_follow_once_then_rollback_pauses(self):
        self.policy("disable", role="api")
        self.policy()
        for sha in ("a" * 40, "b" * 40):
            self.poll(sha)
            with self.assertRaises(WorkflowError):
                self.store.submit("one", "id", "rev", None, "stop")
            self.assertEqual(self.finish()["source_revision"], sha)
            self.poll(sha)
            self.assertIsNone(self.store.active("one"))
        self.assertEqual(self.store.latest_deployment("one"), ([], 0))
        self.assertEqual(self.store.deployments("one"), [])
        self.policy("rollback", 3)
        self.assertEqual(self.finish()["source_revision"], "a" * 40)
        self.store.observe("one", "state", self.vpc, "running", "services_observed")
        self.assertEqual(self.poll("b" * 40), 0)
        self.assertFalse(self.view()["apps"][0]["enabled"])
        self.assertEqual(len(self.view()["history"]), 3)

    def test_no_retry_loop_and_manual_retry(self):
        self.policy("disable", role="api")
        self.policy()
        self.poll("a" * 40)
        self.finish("failed")
        self.poll("a" * 40)
        self.assertIsNone(self.store.active("one"))
        self.assertIsNone(self.view()["apps"][0]["current"])
        with self.assertRaises(WorkflowError):
            self.policy("disable", 1)
        self.policy("enable", 2)
        self.poll("a" * 40)
        self.finish()
        self.assertEqual(self.view()["apps"][0]["current"], "a" * 40)

    def test_serializes_roles_and_reuses_lookups_across_stacks(self):
        releases.set_policy(self.store, "two", self.vpc, "api", 0, "disable")
        self.store.observe("two", "state", self.vpc, "running", "services_observed")
        self.assertEqual(self.poll("a" * 40), 2)
        self.assertEqual(len(self.view()["history"]), 1)
        first = self.finish()["action"]
        self.poll("a" * 40)
        self.assertNotEqual(self.finish()["action"], first)
        self.assertEqual(self.store.active("two")["action"], "update_web")

    def test_api_rejects_foreign_scope_and_untrusted_input(self):
        data = dict(vpc_id=self.vpc, role="api", version=0, operation="enable")
        with self.assertRaises(ValidationError):
            ansible_api.ReleasePolicy(**data, revision="a" * 40)
        with patch.multiple(ansible_api, selected_stack=lambda _: self.stack,
                            workflow=lambda _: SimpleNamespace(store=self.store, source=self.source),
                            load_runner=lambda _: self.runner, resolve_source=lambda _: self.source):
            body = ansible_api.ReleasePolicy(**data)
            view = ansible_api.update_release("one", body)
            self.assertTrue(view["apps"][1]["enabled"])
            body.vpc_id = "another"
            with self.assertRaises(HTTPException) as conflict:
                ansible_api.update_release("one", body)
            self.assertEqual(conflict.exception.status_code, 409)


class WorkerDeliveryTest(TestCase):
    def test_worker_limits_hosts_and_refuses_drift(self):
        scripts = Path(__file__).resolve().parents[2] / "deploy/scripts"
        spec = importlib.util.spec_from_file_location("ansible_web_worker", scripts / "ansible-web-worker.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        worker = Mock(uid=f"{os.getuid()}:{os.getgid()}")
        worker.releases.PrivateReleaseAssets.return_value.for_role.return_value = {"url": "signed"}
        worker.exec_playbook.return_value = 0
        root = Path(self.enterContext(TemporaryDirectory()))
        stack = Mock(config={"web_binding": True, "distribution": "Amazon"})
        stack.outputs.return_value = (b"state", {}, "vpc", None)
        stack.state.return_value = b"state"
        stack.inventory.return_value = ({"a": ("web-ip", "web"), "b": ("api-ip", "api")}, set())
        stack.connections.return_value = nullcontext({"a": 1234})
        host = dict(ansible_host="web-ip", ansible_user="user", ansible_private_key_file="key",
                    ansible_ssh_common_args="safe")
        inv = root / "deployment.json"
        inv.write_text(json.dumps({"all": {"children": {"web": {"hosts": {"a": host}}, "api": {}}}}))
        run = dict(action="update_web", source_revision="a" * 40, run_id=str(uuid4()),
                   vpc_id="stale", state_digest=hashlib.sha256(b"state").hexdigest())
        with self.assertRaises(module.Blocked):
            module.Worker.deliver_app(worker, run, stack, root, Mock())
        stack.connections.assert_not_called()
        run["vpc_id"] = "vpc"
        module.Worker.deliver_app(worker, run, stack, root, Mock())
        children = json.loads(inv.read_text())["all"]["children"]
        self.assertEqual(list(children), ["web"])
        delegated = children["web"]["hosts"]["a"]
        self.assertEqual(delegated["ansible_connection"], "ssh")
        self.assertEqual(delegated["ansible_host"], "web-ip")
        self.assertEqual(delegated["ansible_port"], 1234)
        self.assertEqual(delegated["ansible_ssh_common_args"], "safe -o HostName=127.0.0.1")
        self.assertEqual(list(stack.connections.call_args.args[1]), ["a"])
        self.assertEqual(worker.exec_playbook.call_args.args[3], module.APP_PLAYBOOK)
        self.assertEqual(worker.exec_playbook.call_args.kwargs["variables"]["delivery_hosts"], ["a"])
