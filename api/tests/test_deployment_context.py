import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException

from app.ansible_api import workflow
from app.deployments import context
from app.stack_state import WORKER_INDEX
from app.stacks import StackConfig


class DeploymentContextTests(TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory()))
        self.index = self.work / WORKER_INDEX
        self.enterContext(patch.dict(os.environ, {
            "MGMT_ENV": "prod", "MGMT_ANSIBLE_WEB_STATE_DIR": str(self.work),
        }, clear=True))
        self.enterContext(patch.object(context, "time", return_value=100))
        self.stack = StackConfig(stack_id="example", display_name="Example", project="fixture",
                                 region="ap-northeast-2", terraform_lineage=uuid4(), vpc_id="vpc-12345678")
        self.row = {"vpc_id": self.stack.vpc_id, "lineage": str(self.stack.terraform_lineage),
                    "revision": "b" * 64, "can_start": True}

    def publish(self, at=100, **changes):
        self.index.write_text(json.dumps({"version": 1, "observed_at": at,
                                         "stacks": {"example": {**self.row, **changes}}}))

    def reason(self, code):
        with self.assertRaises(HTTPException) as failure:
            workflow(self.stack)
        self.assertEqual(failure.exception.status_code, 503)
        self.assertEqual(failure.exception.detail["code"], "workflow_disabled")
        self.assertEqual(failure.exception.detail["reason_code"], code)

    def test_read_once_per_lookup_and_never_cache_across_requests(self):
        self.publish(at=40)
        with patch.object(context, "_worker_entry", wraps=context._worker_entry) as read:
            self.assertTrue(workflow(self.stack).source.can_start)
            self.assertEqual(read.call_count, 1)
            self.publish(can_start=False)
            self.assertFalse(workflow(self.stack).source.can_start)
            self.assertEqual(read.call_count, 2)

    def test_distinguishes_missing_stale_invalid_and_unregistered(self):
        self.reason("worker_index_missing")
        self.publish(at=39)
        self.reason("worker_stale")
        self.publish(at=101)
        self.reason("worker_index_invalid")
        self.publish(at=float("nan"))
        self.reason("worker_index_invalid")
        self.publish(revision="incomplete")
        self.reason("worker_index_invalid")
        self.index.write_text('{"version":1,"observed_at":100,"stacks":{}}')
        self.reason("worker_unregistered")

    def test_never_use_a_different_vpc_or_lineage(self):
        self.publish(vpc_id="vpc-aaaaaaaa")
        self.reason("worker_scope_changed")
        self.publish(lineage=str(uuid4()))
        self.reason("worker_scope_changed")

    def test_old_static_registration_without_worker_index(self):
        with patch.dict(os.environ, MGMT_ANSIBLE_WEB_STACKS="other,example", MGMT_ANSIBLE_DEPLOY_REVISION="a" * 64):
            stack = self.stack.model_copy(update={"terraform_lineage": None})
            self.assertEqual(workflow(stack).source.revision, "a" * 64)

    def test_explicit_manual_registration_with_lineage_can_be_absent_from_web_index(self):
        with patch.dict(os.environ, MGMT_ANSIBLE_WEB_STACKS="example", MGMT_ANSIBLE_DEPLOY_REVISION="a" * 64):
            self.assertEqual(workflow(self.stack).source.revision, "a" * 64)
            self.index.write_text('{"version":1,"observed_at":100,"stacks":{}}')
            self.assertEqual(workflow(self.stack).source.revision, "a" * 64)
            self.publish(vpc_id="vpc-aaaaaaaa")
            self.reason("worker_scope_changed")

    def test_web_registration_never_falls_back_to_static_source(self):
        self.stack = self.stack.model_copy(update={"vpc_mode": "existing"})
        with patch.dict(os.environ, MGMT_ANSIBLE_WEB_STACKS="example", MGMT_ANSIBLE_DEPLOY_REVISION="a" * 64):
            self.reason("worker_index_missing")
            self.publish(at=39)
            self.reason("worker_stale")

    def test_stale_worker_does_not_remove_the_shared_operation_lock(self):
        self.publish(at=20)
        self.reason("worker_stale")
        self.assertIsNotNone(context.interlock_store("example", web_managed=True))
