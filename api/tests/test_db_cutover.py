import io
import json
import math
import os
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from uuid import uuid4

import boto3
from botocore.exceptions import ClientError, EndpointConnectionError, WaiterError
from botocore.stub import Stubber
from fastapi.testclient import TestClient

from app.db_cutover import CutoverError, RecoveryConfig, cutover
from app.db_recovery import latest_backup, main, recover, run_restore, select_latest_backup, wait_for_primary_stop
from app.incidents import IncidentStore
from app.main import app, verify_pending_incidents
from tests import isolate_management_endpoint
from app.recovery_status import WATCH_FILENAME, RecoveryStatus, read_recovery_status, read_recovery_watch, write_recovery_status
from app.traffic import Probe, TrafficSnapshot

SOURCE = "i-00000000000000071"
TARGET = "i-00000000000000072"
BACKUP = "a" * 32
INCIDENT_DSN = os.getenv("ALBATROSS_INCIDENT_TEST_DSN")


class DatabaseCutoverTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        self.config = RecoveryConfig(
            backup_bucket="backup-example", backup_region="ap-northeast-2", backup_project="recovery-test",
            hosted_zone_id="ZPRIVATE", primary_id=SOURCE, primary_private_ip="10.48.1.20", restore_ids=[TARGET],
        )
        self.ec2 = Mock()
        self.source = {
            "InstanceId": SOURCE, "PrivateIpAddress": "10.48.1.20", "State": {"Name": "stopped"},
            "VpcId": "vpc-1", "Placement": {"AvailabilityZone": "ap-northeast-2a"},
            "Tags": [{"Key": "Project", "Value": "recovery-test"}, {"Key": "Role", "Value": "db"}],
        }
        self.target = {
            "InstanceId": TARGET, "PrivateIpAddress": "10.48.2.20", "State": {"Name": "running"},
            "VpcId": "vpc-1", "Placement": {"AvailabilityZone": "ap-northeast-2c"},
            "Tags": [{"Key": "Project", "Value": "recovery-test"}, {"Key": "Role", "Value": "db_restore"}],
        }
        self.ec2.describe_instances.return_value = {"Reservations": [{"Instances": [self.source, self.target]}]}
        self.record = {"Name": "db.lab.internal.", "Type": "A", "TTL": 30, "ResourceRecords": [{"Value": "10.48.1.20"}]}
        self.route53 = Mock()
        self.route53.get_hosted_zone.return_value = {
            "HostedZone": {"Name": "lab.internal.", "Config": {"PrivateZone": True}},
            "VPCs": [{"VPCRegion": "ap-northeast-2", "VPCId": "vpc-1"}],
        }
        self.route53.list_resource_record_sets.return_value = {"ResourceRecordSets": [self.record]}
        self.route53.change_resource_record_sets.return_value = {"ChangeInfo": {"Id": "change-1"}}
        self.s3 = Mock()
        self.manifest = {
            "schema": 1, "project": "recovery-test", "source_instance_id": SOURCE, "database": "appdb",
            "backup_id": BACKUP, "archive_sha256": "b" * 64,
        }
        self.receipt = {**self.manifest, "instance_id": TARGET, "verified": True}
        self.s3.get_object.side_effect = lambda **kwargs: {
            "Body": io.BytesIO(json.dumps(self.receipt if kwargs["Key"].startswith("receipts/") else self.manifest).encode()),
        }

    def execute(self, apply=False):
        return cutover(self.ec2, self.s3, self.route53, self.config, TARGET, BACKUP, apply=apply)

    def primary_no_longer_listed(self, *, code="InvalidInstanceID.NotFound"):
        def describe(InstanceIds):
            if InstanceIds == [SOURCE]:
                raise ClientError({"Error": {"Code": code, "Message": "test response"}}, "DescribeInstances")
            self.assertEqual(InstanceIds, [TARGET])
            return {"Reservations": [{"Instances": [self.target]}]}

        self.ec2.describe_instances.side_effect = describe
        return self.ec2.get_paginator.return_value.paginate

    def test_dry_run_and_verified_exchange_preserve_record_ttl(self):
        self.assertEqual(self.execute()["state"], "verified")
        self.route53.change_resource_record_sets.assert_not_called()
        self.assertEqual(self.execute(apply=True)["state"], "active")
        changes = self.route53.change_resource_record_sets.call_args.kwargs["ChangeBatch"]["Changes"]
        self.assertEqual(changes, [
            {"Action": "DELETE", "ResourceRecordSet": self.record},
            {"Action": "CREATE", "ResourceRecordSet": {**self.record, "ResourceRecords": [{"Value": "10.48.2.20"}]}},
        ])
        self.record["ResourceRecords"] = [{"Value": "10.48.2.20"}]
        self.assertEqual(self.execute(apply=True)["state"], "already_active")
        self.assertEqual(self.route53.change_resource_record_sets.call_count, 1)

    def test_refuses_a_running_source_or_a_mismatched_receipt(self):
        self.source["State"]["Name"] = "running"
        with self.assertRaises(CutoverError):
            self.execute(apply=True)
        self.s3.get_object.assert_not_called()
        self.source["State"]["Name"] = "stopped"
        self.receipt["archive_sha256"] = "c" * 64
        with self.assertRaises(CutoverError):
            self.execute(apply=True)
        self.route53.change_resource_record_sets.assert_not_called()

    def test_restores_after_terminated_instance_disappears_from_ec2(self):
        self.config = self.config.model_copy(update={
            "vpc_id": "vpc-1", "primary_availability_zone": "ap-northeast-2a",
        })
        paginate = self.primary_no_longer_listed()
        paginate.return_value = [{"NetworkInterfaces": []}]
        stages = []
        restore = Mock()

        result = recover(self.ec2, self.s3, self.route53, self.config, TARGET, BACKUP, restore=restore,
                         publish=lambda status: stages.append(status.phase), apply=True)

        self.assertEqual(result["state"], "active")
        self.assertEqual(stages, ["restoring", "switching_dns", "switching_dns", "dns_active"])
        restore.assert_called_once_with("10.48.2.20")
        self.route53.change_resource_record_sets.assert_called_once()
        expected_filters = [
            {"Name": "vpc-id", "Values": ["vpc-1"]},
            {"Name": "addresses.private-ip-address", "Values": ["10.48.1.20"]},
        ]
        self.assertEqual([call.kwargs["Filters"] for call in paginate.call_args_list], [expected_filters] * 4)

    def test_rechecks_the_old_address_before_dns_change(self):
        self.config = self.config.model_copy(update={
            "vpc_id": "vpc-1", "primary_availability_zone": "ap-northeast-2a",
        })
        paginate = self.primary_no_longer_listed()
        paginate.side_effect = [
            [{"NetworkInterfaces": []}],
            [{"NetworkInterfaces": []}, {"NetworkInterfaces": [{"NetworkInterfaceId": "eni-other"}]}],
        ]
        stages = []
        with self.assertRaisesRegex(CutoverError, "아직 VPC 네트워크 인터페이스"):
            recover(self.ec2, self.s3, self.route53, self.config, TARGET, BACKUP, restore=Mock(),
                    publish=lambda status: stages.append(status.phase), apply=True)
        self.assertEqual(stages, ["restoring", "switching_dns", "dns_failed"])
        self.route53.change_resource_record_sets.assert_not_called()

    def test_missing_primary_requires_enrollment_and_a_successful_address_lookup(self):
        paginate = self.primary_no_longer_listed()
        with self.assertRaisesRegex(CutoverError, "최초 배포"):
            self.execute(apply=True)
        paginate.assert_not_called()

        self.config = self.config.model_copy(update={
            "vpc_id": "vpc-1", "primary_availability_zone": "ap-northeast-2a",
        })
        self.primary_no_longer_listed(code="UnauthorizedOperation")
        with self.assertRaises(ClientError):
            self.execute(apply=True)
        paginate.assert_not_called()

        self.primary_no_longer_listed()
        paginate.side_effect = ClientError({"Error": {"Code": "UnauthorizedOperation"}}, "DescribeNetworkInterfaces")
        with self.assertRaises(ClientError):
            self.execute(apply=True)
        self.s3.get_object.assert_not_called()
        self.route53.change_resource_record_sets.assert_not_called()

    def test_recovery_runs_restore_once_and_exposes_each_verified_stage(self):
        stages = []
        restore = Mock()
        with TemporaryDirectory() as temporary:
            journal = Path(temporary) / "status.json"

            def publish(status):
                stages.append(status.phase)
                write_recovery_status(journal, status)

            def execute(apply):
                return recover(self.ec2, self.s3, self.route53, self.config, TARGET, BACKUP,
                               restore=restore, publish=publish, apply=apply, previous=read_recovery_status(journal))

            self.assertEqual(execute(False)["state"], "ready_to_restore")
            restore.assert_not_called()
            self.assertFalse(journal.exists())

            self.assertEqual(execute(True)["state"], "active")
            self.assertEqual(stages, ["restoring", "switching_dns", "switching_dns", "dns_active"])
            restore.assert_called_once_with("10.48.2.20")
            completed = read_recovery_status(journal)
            self.assertEqual(completed.change_id, "change-1")

            self.record["ResourceRecords"] = [{"Value": "10.48.2.20"}]
            self.assertEqual(execute(True)["state"], "already_active")
            self.assertEqual(restore.call_count, 1)
            self.assertEqual(self.route53.change_resource_record_sets.call_count, 1)
            self.assertEqual(read_recovery_status(journal), completed)

            env = {"MGMT_ENV": "prod", "MGMT_AWS_PROJECT": self.config.backup_project,
                   "AWS_REGION": self.config.backup_region, "MGMT_DB_RECOVERY_STATUS_FILE": str(journal)}
            with patch.dict("os.environ", env, clear=True):
                response = TestClient(app).get("/api/database/recovery")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual((response.json()["phase"], response.json()["target_id"]), ("dns_active", TARGET))
            with patch.dict("os.environ", {**env, "MGMT_AWS_PROJECT": "other-project"}, clear=True):
                self.assertIsNone(TestClient(app).get("/api/database/recovery").json())

    def test_resumes_the_saved_route53_waiter_before_the_record_readback(self):
        restore = Mock()
        accepted = "/change/C123"
        self.route53.change_resource_record_sets.return_value = {"ChangeInfo": {"Id": accepted}}
        with TemporaryDirectory() as directory:
            journal = Path(directory) / "status.json"

            def publish(status):
                write_recovery_status(journal, status)

            def execute(backup=BACKUP):
                return recover(self.ec2, self.s3, self.route53, self.config, TARGET, backup,
                               restore=restore, publish=publish, apply=True, previous=read_recovery_status(journal))

            def timeout(**_):
                pending = read_recovery_status(journal)
                self.assertEqual((pending.phase, pending.change_id, pending.hosted_zone_id),
                                 ("switching_dns", accepted, self.config.hosted_zone_id))
                raise WaiterError(name="resource_record_sets_changed", reason="still pending", last_response={})

            self.route53.get_waiter.return_value.wait.side_effect = timeout
            with self.assertRaises(WaiterError):
                execute()
            previous = read_recovery_status(journal)
            self.assertEqual((previous.phase, previous.change_id), ("dns_failed", accepted))
            with self.assertRaisesRegex(CutoverError, "같은 복구 대상 및 백업"):
                execute("d" * 32)
            self.assertEqual(read_recovery_status(journal), previous)

            self.route53.list_resource_record_sets.side_effect = [
                {"ResourceRecordSets": [self.record]},
                {"ResourceRecordSets": [{**self.record, "ResourceRecords": [{"Value": "10.48.2.20"}]}]},
            ]
            sdk = boto3.client("route53", aws_access_key_id="fixture", aws_secret_access_key="fixture")
            with Stubber(sdk) as stub, patch("botocore.waiter.time.sleep") as delay:
                for status in ("PENDING", "INSYNC"):
                    stub.add_response("get_change", {"ChangeInfo": {
                        "Id": accepted, "Status": status, "SubmittedAt": datetime.now(UTC),
                    }}, {"Id": accepted})
                self.route53.get_waiter.side_effect = sdk.get_waiter
                result = execute()
                stub.assert_no_pending_responses()
                delay.assert_called_once_with(5)

            self.assertEqual((result["state"], result["change_id"]), ("already_active", accepted))
            self.assertEqual(read_recovery_status(journal).phase, "dns_active")
            self.assertEqual(read_recovery_status(journal).change_id, accepted)
            restore.assert_called_once()
            self.route53.change_resource_record_sets.assert_called_once()

    def test_found_recovery_address_without_change_id_reports_record_observed(self):
        self.record["ResourceRecords"] = [{"Value": "10.48.2.20"}]
        restore = Mock()
        verify = Mock()
        stages = []
        result = recover(self.ec2, self.s3, self.route53, self.config, TARGET, BACKUP,
                         restore=restore, publish=stages.append, apply=True, verify=verify)
        self.assertEqual(result["state"], "already_active")
        self.assertEqual([(status.phase, status.change_id) for status in stages], [("dns_observed", None)])
        legacy = stages[0].model_copy(update={"phase": "dns_active", "hosted_zone_id": None})
        recover(self.ec2, self.s3, self.route53, self.config, TARGET, BACKUP,
                restore=restore, publish=stages.append, apply=True, previous=legacy, verify=verify)
        self.assertEqual((stages[-1].phase, stages[-1].change_id), ("dns_observed", None))
        restore.assert_not_called()
        self.assertEqual([call.args for call in verify.call_args_list], [("10.48.2.20",), ("10.48.2.20",)])
        self.route53.change_resource_record_sets.assert_not_called()
        self.route53.get_waiter.assert_not_called()

    def test_an_old_receipt_cannot_relabel_the_active_restore(self):
        self.record["ResourceRecords"] = [{"Value": "10.48.2.20"}]
        active = RecoveryStatus(
            region=self.config.backup_region, project=self.config.backup_project, vpc_id="vpc-1",
            primary_id=SOURCE, target_id=TARGET, backup_id="b" * 32, endpoint=self.record["Name"],
            phase="dns_active", updated_at=datetime.now(UTC), hosted_zone_id=self.config.hosted_zone_id, change_id="change-1",
        )
        publish, restore, verify = Mock(), Mock(), Mock()
        with self.assertRaisesRegex(CutoverError, "현재 사용 중인 복구 기록"):
            recover(self.ec2, self.s3, self.route53, self.config, TARGET, BACKUP,
                    restore=restore, publish=publish, apply=True, previous=active, verify=verify)
        publish.assert_not_called()
        restore.assert_not_called()
        verify.assert_not_called()
        self.route53.change_resource_record_sets.assert_not_called()

    def test_dns_readback_needs_a_successful_live_database_verification(self):
        self.record["ResourceRecords"] = [{"Value": "10.48.2.20"}]
        publish = Mock()
        verify = Mock(side_effect=CutoverError("different database marker"))
        with self.assertRaisesRegex(CutoverError, "different database marker"):
            recover(self.ec2, self.s3, self.route53, self.config, TARGET, BACKUP,
                    restore=Mock(), publish=publish, apply=True, verify=verify)
        verify.assert_called_once_with("10.48.2.20")
        publish.assert_not_called()

    def test_recovery_has_an_explicit_failure_when_the_database_proof_does_not_match(self):
        self.receipt["archive_sha256"] = "c" * 64
        events = []
        with self.assertRaises(CutoverError):
            recover(self.ec2, self.s3, self.route53, self.config, TARGET, BACKUP,
                    restore=Mock(), publish=lambda status: events.append(status.phase), apply=True)
        self.assertEqual(events, ["restoring", "restore_failed"])
        self.route53.change_resource_record_sets.assert_not_called()

    def test_recovery_rechecks_the_source_state_after_restore_before_changing_dns(self):
        events = []

        def source_restarted(_address):
            self.source["State"]["Name"] = "running"

        with self.assertRaises(CutoverError):
            recover(self.ec2, self.s3, self.route53, self.config, TARGET, BACKUP,
                    restore=source_restarted, publish=lambda status: events.append(status.phase), apply=True)
        self.assertEqual(events, ["restoring", "switching_dns", "dns_failed"])
        self.route53.change_resource_record_sets.assert_not_called()

    def test_cutover_rechecks_the_primary_after_receipt_verification(self):
        get_object = self.s3.get_object.side_effect

        def receipt_after_restart(**kwargs):
            if kwargs["Key"].startswith("receipts/"):
                self.source["State"]["Name"] = "running"
            return get_object(**kwargs)

        self.s3.get_object.side_effect = receipt_after_restart
        with self.assertRaises(CutoverError):
            self.execute(apply=True)
        self.route53.change_resource_record_sets.assert_not_called()

    def test_selects_latest_complete_matching_backup_across_s3_pages(self):
        older, foreign, incomplete, wrong_size, undated = (character * 32 for character in "bcdef")
        snapshot = datetime(2026, 11, 26, 1, tzinfo=UTC)

        def item(backup, name, offset, size=4096):
            return {"Key": f"backups/{backup}/{name}", "LastModified": snapshot + timedelta(seconds=offset), "Size": size}

        pages = self.s3.get_paginator.return_value.paginate
        pages.return_value = [
            {"Contents": [item(BACKUP, "manifest.json", 2), item(older, "manifest.json", 6), item(foreign, "data.dump", 3)]},
            {"Contents": [item(incomplete, "manifest.json", 5), item(foreign, "manifest.json", 3), item(wrong_size, "manifest.json", 4)]},
            {"Contents": [item(BACKUP, "data.dump", 2), item(wrong_size, "data.dump", 4, size=512), item(older, "data.dump", 6)]},
            {"Contents": [item(undated, "data.dump", 7), item(undated, "manifest.json", 7)]},
        ]

        def manifest(Bucket, Key):
            self.assertEqual(Bucket, self.config.backup_bucket)
            identity = Key.split("/")[1]
            created_at = snapshot - timedelta(seconds=1) if identity == older else snapshot
            data = {**self.manifest, "backup_id": identity, "archive_bytes": 4096}
            if identity != undated:
                data["created_at"] = created_at.isoformat()
            if identity == foreign:
                data["source_instance_id"] = "i-other"
            return {"Body": io.BytesIO(json.dumps(data).encode())}

        self.s3.get_object.side_effect = manifest
        chosen = latest_backup(self.s3, self.config)
        self.assertEqual((chosen.backup_id, chosen.created_at), (BACKUP, snapshot))
        self.s3.get_paginator.assert_called_once_with("list_objects_v2")
        pages.assert_called_once_with(Bucket=self.config.backup_bucket, Prefix="backups/")
        self.assertCountEqual([call.kwargs["Key"].split("/")[1] for call in self.s3.get_object.call_args_list],
                              [wrong_size, foreign, older, BACKUP, undated])

        pages.return_value = [pages.return_value[-1]]
        legacy = latest_backup(self.s3, self.config)
        self.assertEqual((legacy.backup_id, legacy.created_at), (undated, None))

    def test_latest_retry_reuses_the_backup_already_selected_for_this_target(self):
        with TemporaryDirectory() as temporary:
            journal = Path(temporary) / "status.json"
            status = RecoveryStatus(
                region=self.config.backup_region, project=self.config.backup_project, vpc_id="vpc-1",
                primary_id=SOURCE, target_id=TARGET, backup_id=BACKUP, endpoint=self.record["Name"],
                phase="dns_failed", updated_at=datetime.now(UTC),
            )
            write_recovery_status(journal, status)
            self.assertEqual(select_latest_backup(self.ec2, self.s3, self.route53, self.config, TARGET, journal), BACKUP)
            self.record["ResourceRecords"] = [{"Value": "10.48.2.20"}]
            self.assertEqual(select_latest_backup(self.ec2, self.s3, self.route53, self.config, TARGET, journal), BACKUP)
            write_recovery_status(journal, status.model_copy(update={"primary_id": "i-other"}))
            with self.assertRaisesRegex(CutoverError, "--backup-id"):
                select_latest_backup(self.ec2, self.s3, self.route53, self.config, TARGET, journal)
        self.s3.get_paginator.assert_not_called()

    def test_latest_cli_previews_the_single_enrolled_target_without_applying(self):
        uploaded_at = datetime(2026, 11, 26, 1, tzinfo=UTC)
        self.manifest.update(archive_bytes=4096, created_at=uploaded_at.isoformat())
        self.s3.get_paginator.return_value.paginate.return_value = [{"Contents": [
            {"Key": f"backups/{BACKUP}/data.dump", "Size": 4096},
            {"Key": f"backups/{BACKUP}/manifest.json", "LastModified": uploaded_at},
        ]}]
        clients = {"ec2": self.ec2, "s3": self.s3, "route53": self.route53}
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            config = directory / "database-recovery.json"
            config.write_text(self.config.model_dump_json(), encoding="utf-8")
            argv = ["db_recovery", "--config", str(config), "--inventory", "deployment.json",
                    "--variables", "vault.yml", "--latest"]
            with patch("sys.argv", argv), patch("app.db_recovery.boto3.Session") as session, redirect_stdout(io.StringIO()) as out:
                session.return_value.client.side_effect = clients.__getitem__
                main()
            result = json.loads(out.getvalue())
            self.assertEqual((result["state"], result["backup_id"], result["recovery_instance"]), ("ready_to_restore", BACKUP, TARGET))
            self.assertEqual(result["backup_created_at"], uploaded_at.isoformat())
            self.assertFalse((directory / "database-recovery-status.json").exists())
        self.route53.change_resource_record_sets.assert_not_called()

    def test_watch_waits_until_the_primary_is_stopped_to_choose_and_restore_a_backup(self):
        self.source["State"]["Name"] = "running"
        self.config.vpc_id = "vpc-1"
        uploaded_at = datetime.now(UTC)
        self.manifest.update(archive_bytes=4096, created_at=uploaded_at.isoformat())
        self.s3.get_paginator.return_value.paginate.return_value = [{"Contents": [
            {"Key": f"backups/{BACKUP}/data.dump", "Size": 4096},
            {"Key": f"backups/{BACKUP}/manifest.json", "LastModified": uploaded_at},
        ]}]
        clients = {"ec2": self.ec2, "s3": self.s3, "route53": self.route53}
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            config = directory / "database-recovery.json"
            config.write_text(self.config.model_dump_json(), encoding="utf-8")
            journal = directory / "database-recovery-status.json"
            watch = directory / WATCH_FILENAME
            states = iter(("stopping", "stopped"))
            lock = Mock(LOCK_EX=2, LOCK_NB=4)
            restore = Mock()
            incident_id = uuid4()

            def poll_again(_seconds):
                self.s3.get_paginator.assert_not_called()
                self.s3.get_object.assert_not_called()
                self.route53.get_hosted_zone.assert_not_called()
                restore.assert_not_called()
                lock.flock.assert_called_once()
                self.assertFalse(journal.exists())
                self.assertEqual(read_recovery_watch(watch).phase, "waiting")
                self.source["State"]["Name"] = next(states)

            argv = ["db_recovery", "--config", str(config), "--inventory", "deployment.json",
                    "--variables", "vault.yml", "--watch", "--latest", "--apply"]
            with (
                patch("sys.argv", argv),
                patch.dict("sys.modules", {"fcntl": lock}),
                patch.dict(os.environ, {"MGMT_ENV": "prod"}),
                patch("app.db_recovery.boto3.Session") as session,
                patch("app.db_recovery.database_dsn"),
                patch("app.db_recovery.IncidentStore") as incidents,
                patch("app.db_recovery.sleep", side_effect=poll_again) as pause,
                patch("app.db_recovery.run_restore", restore),
                redirect_stdout(io.StringIO()) as out,
                redirect_stderr(io.StringIO()),
            ):
                session.return_value.client.side_effect = clients.__getitem__
                incidents.return_value.begin.return_value = incident_id
                main()
            self.assertEqual(pause.call_count, 2)
            lock.flock.assert_called_once()
            restore.assert_called_once()
            self.assertEqual(restore.call_args.args[3:6], (TARGET, BACKUP, "10.48.2.20"))
            self.assertEqual(restore.call_args.kwargs["vpc_id"], "vpc-1")
            self.assertEqual(restore.call_args.kwargs["incident_id"], incident_id)
            self.assertEqual(json.loads(out.getvalue())["state"], "active")
            self.assertEqual(read_recovery_status(journal).phase, "dns_active")
            self.assertEqual(read_recovery_watch(watch).phase, "completed")
            self.route53.change_resource_record_sets.assert_called_once()
            with patch.dict("os.environ", {
                "MGMT_ENV": "prod", "AWS_REGION": self.config.backup_region, "MGMT_AWS_PROJECT": self.config.backup_project,
                "MGMT_DB_RECOVERY_STATUS_FILE": str(journal),
            }):
                response = TestClient(app).get("/api/database/recovery-watch")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["phase"], "completed")
                self.assertEqual(response.json()["target_id"], TARGET)

    def test_watch_rejects_a_running_source_with_a_mismatched_address(self):
        self.source["State"]["Name"] = "running"
        self.source["PrivateIpAddress"] = "10.48.1.23"
        with patch("app.db_recovery.sleep") as pause, redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(CutoverError, "운영 DB IP"):
                wait_for_primary_stop(self.ec2, self.config, TARGET)
        pause.assert_not_called()

    @skipUnless(INCIDENT_DSN, "Set ALBATROSS_INCIDENT_TEST_DSN to an isolated PostgreSQL database")
    def test_prod_incident_records_recovery_and_requires_fresh_app_proof(self):
        store = IncidentStore(INCIDENT_DSN)
        store.initialize(Path(__file__).resolve().parents[2] / "mgmt-db" / "sql")
        project = f"incident-test-{uuid4().hex}"
        self.config.backup_project = project
        self.source["Tags"][0]["Value"] = project
        self.target["Tags"][0]["Value"] = project
        self.manifest.update(project=project, created_at=(datetime.now(UTC) - timedelta(minutes=15)).isoformat())
        self.receipt.update(project=project)
        env = {"MGMT_ENV": "prod", "MGMT_DB_DSN": INCIDENT_DSN, "AWS_REGION": self.config.backup_region,
               "MGMT_AWS_PROJECT": project, "MGMT_DR_RTO_SECONDS": "600", "MGMT_DR_RPO_SECONDS": "1800"}

        def cleanup():
            with store.connect() as connection:
                connection.execute("DELETE FROM albatross_incident WHERE project = %s", (project,))

        self.addCleanup(cleanup)
        with TemporaryDirectory() as temporary:
            config = Path(temporary) / "database-recovery.json"
            config.write_text(self.config.model_dump_json(), encoding="utf-8")
            argv = ["db_recovery", "--config", str(config), "--inventory", "deployment.json",
                    "--variables", "vault.yml", "--watch", "--apply", "--backup-id", BACKUP]
            with (
                patch.dict(os.environ, env, clear=True),
                patch("sys.argv", argv),
                patch.dict("sys.modules", {"fcntl": Mock(LOCK_EX=2, LOCK_NB=4)}),
                patch("app.db_recovery.boto3.Session") as session,
                patch("app.db_recovery.run_restore") as restore,
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()),
            ):
                session.return_value.client.side_effect = {"ec2": self.ec2, "s3": self.s3, "route53": self.route53}.__getitem__
                main()
                self.record["ResourceRecords"] = [{"Value": "10.48.2.20"}]
                main()
                restore.assert_called_once()

                client = TestClient(app)
                items = client.get("/api/incidents").json()
                self.assertEqual(len(items), 1)
                incident, = store.list_incidents(("prod", env["AWS_REGION"], project))
                written = read_recovery_status(config.with_name("database-recovery-status.json"))
                self.assertEqual(incident.id, written.incident_id)
                self.assertEqual(incident.phase, "dns_confirmed")
                self.assertIsNone(incident.recovery_seconds)
                self.assertEqual(incident.target_rto_seconds, 600)
                self.assertGreaterEqual(incident.estimated_loss_seconds, 900)

                started = incident.dns_ready_at + timedelta(seconds=1)
                proof = Probe(path="/db-readiness", outcome="observed", started_at=started,
                              finished_at=started + timedelta(seconds=2), status_code=200, node_id="i-app",
                              edge_arn="alb", database_state="connected", database_node_id=TARGET)
                stale = proof.model_copy(update={"started_at": incident.dns_ready_at - timedelta(seconds=1)})
                wrong_db = proof.model_copy(update={"database_node_id": SOURCE})
                traffic = TrafficSnapshot(vpc_id="vpc-1", collected_at=proof.finished_at, edges=[], health=[], probes=[stale, wrong_db])
                with patch("app.main.traffic_state", return_value=traffic):
                    verify_pending_incidents()
                    self.assertEqual(len(store.awaiting_verification(env["AWS_REGION"], project)), 1)
                    traffic.probes.append(proof)
                    verify_pending_incidents()
                    verify_pending_incidents()

                detail = client.get(f"/api/incidents/{incident.id}").json()
                self.assertEqual(detail["incident"]["phase"], "app_verified")
                self.assertEqual(datetime.fromisoformat(detail["incident"]["recovered_at"]), proof.finished_at)
                self.assertEqual(detail["incident"]["recovery_seconds"], math.ceil((proof.finished_at - incident.detected_at).total_seconds()))
                self.assertEqual([event["kind"] for event in detail["events"]], [
                    "detected", "restore_started", "restore_verified", "dns_started", "dns_confirmed", "app_verified",
                ])
                self.assertEqual(detail["events"][-1]["subject"], "i-app")
                main()
                restore.assert_called_once()
                self.assertEqual(len(client.get("/api/incidents").json()), 1)
                with patch.dict(os.environ, {"MGMT_ENV": "dev"}):
                    self.assertEqual(client.get(f"/api/incidents/{incident.id}").status_code, 404)

    def test_watch_retries_a_transient_endpoint_error_but_not_an_authorization_error(self):
        unavailable = EndpointConnectionError(endpoint_url="https://fixture.invalid/")
        forbidden = ClientError({"Error": {"Code": "UnauthorizedOperation"}}, "DescribeInstances")
        with (
            patch("app.db_recovery.enrolled_databases", side_effect=[unavailable, ("vpc-1", "10.48.2.20"), forbidden]) as lookup,
            patch("app.db_recovery.sleep") as pause,
            redirect_stderr(io.StringIO()),
        ):
            wait_for_primary_stop(self.ec2, self.config, TARGET)
            with self.assertRaises(ClientError):
                wait_for_primary_stop(self.ec2, self.config, TARGET)
        self.assertEqual(lookup.call_count, 3)
        pause.assert_called_once_with(5)

    def test_ansible_inventory_freezes_only_the_enrolled_restore_host(self):
        networks = ["10.48.1.0/24", "10.48.2.0/24"]
        inventory_data = {"all": {"vars": {"db_app_networks": networks}, "children": {
            "db": {"hosts": {SOURCE: {"ansible_host": "10.48.1.20", "albatross_node_id": SOURCE}}},
            "db_restore": {"hosts": {
                TARGET: {"ansible_host": "10.48.2.20", "albatross_node_id": TARGET},
                "i-03": {"ansible_host": "10.48.2.21", "albatross_node_id": "i-03"},
            }},
        }}}

        def invoke(args, **options):
            frozen = Path(args[args.index("-i") + 1])
            data = json.loads(frozen.read_bytes())
            self.assertEqual(list(data), ["db_restore"])
            self.assertEqual(list(data["db_restore"]["hosts"]), [TARGET])
            self.assertEqual(Path(args[3]).name, "recover-db.yml")
            self.assertEqual(args[args.index("--limit") + 1], TARGET)
            values = json.loads(args[-1])
            self.assertEqual((values["primary_id"], values["ansible_host"], values["db_backup_id"]), (SOURCE, "10.48.2.20", BACKUP))
            self.assertEqual(values["db_app_networks"], networks)

        with TemporaryDirectory() as directory:
            inventory = Path(directory) / "deployment.json"
            inventory.write_text(json.dumps(inventory_data), encoding="utf-8")
            variables = Path(directory) / "vault.yml"
            with patch("app.db_recovery.subprocess.run", side_effect=invoke) as runner:
                run_restore(inventory, variables, self.config, TARGET, BACKUP, "10.48.2.20", ask_vault_pass=False)
                with self.assertRaises(CutoverError):
                    run_restore(inventory, variables, self.config, TARGET, BACKUP, "10.48.2.21", ask_vault_pass=False)
                runner.assert_called_once()

    def test_compose_uses_container_paths_and_the_verified_host_alias(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            inventory = path / "deployment.json"
            host = {
                "ansible_host": "10.48.2.20",
                "albatross_node_id": TARGET,
                "ansible_private_key_file": "/host/only/key",
                "ansible_ssh_common_args": "-o UserKnownHostsFile=/host/only/known_hosts",
            }
            inventory.write_text(json.dumps({"all": {"children": {"db_restore": {"hosts": {TARGET: host}}}}}))

            def inspect(args, **_options):
                frozen = json.loads(Path(args[args.index("-i") + 1]).read_bytes())
                selected = frozen["db_restore"]["hosts"][TARGET]
                self.assertEqual(selected["ansible_private_key_file"], str(path / "node_key"))
                self.assertIn(f"HostKeyAlias={TARGET}", selected["ansible_ssh_common_args"])
                self.assertIn("StrictHostKeyChecking=yes", selected["ansible_ssh_common_args"])
                self.assertIn(f"UserKnownHostsFile={path / 'known_hosts'}", selected["ansible_ssh_common_args"])
                self.assertNotIn("/host/only/", str(selected))
                self.assertEqual(Path(args[3]).parent, path)
                self.assertEqual(args[-2:], ["--vault-password-file", str(path / "vault-password")])

            with patch("app.db_recovery.subprocess.run", side_effect=inspect) as runner:
                run_restore(inventory, path / "vault.yml", self.config, TARGET, BACKUP, "10.48.2.20",
                            ask_vault_pass=False, vault_password_file=path / "vault-password", playbook_dir=path,
                            ssh_files=(path / "node_key", path / "known_hosts"))
            runner.assert_called_once()
            self.assertIsNone(runner.call_args.kwargs["env"])

    def test_restore_adds_progress_callback_to_ansible_environment_only_for_restore(self):
        incident_id = uuid4()
        with TemporaryDirectory() as temporary:
            path = Path(temporary)
            plugins = path / "callback_plugins"
            plugins.mkdir()
            (plugins / "albatross_progress.py").touch()
            inventory = path / "deployment.json"
            host = {"ansible_host": "10.48.2.20", "albatross_node_id": TARGET}
            inventory.write_text(json.dumps({"all": {
                "vars": {"db_app_networks": ["10.48.2.0/24"]},
                "children": {"db_restore": {"hosts": {TARGET: host}}},
            }}), encoding="utf-8")
            earlier_plugins = str(path / "existing_plugins")
            environment = {
                "ANSIBLE_CALLBACKS_ENABLED": "profile_tasks, timer",
                "ANSIBLE_CALLBACK_PLUGINS": earlier_plugins,
                "ANSIBLE_CONFIG": str(path / "ansible.cfg"),
                "MGMT_ANSIBLE_PROGRESS_DIR": str(path / "configured"),
                "ALBATROSS_PROGRESS_DIR": str(path / "inherited"),
            }
            with (
                patch.dict(os.environ, environment, clear=True),
                patch("app.db_recovery.subprocess.run") as runner,
            ):
                for verify_only in (False, True):
                    run_restore(inventory, path / "vault.yml", self.config, TARGET, BACKUP, "10.48.2.20",
                                ask_vault_pass=False, playbook_dir=path, verify_only=verify_only,
                                vpc_id="vpc-1", incident_id=incident_id)

            restore, verify = runner.call_args_list
            self.assertEqual(Path(restore.args[0][3]).name, "recover-db.yml")
            self.assertEqual(restore.kwargs["env"], {
                **environment,
                "ANSIBLE_CALLBACKS_ENABLED": "profile_tasks, timer,albatross_progress",
                "ANSIBLE_CALLBACK_PLUGINS": os.pathsep.join((earlier_plugins, str(plugins))),
                "ALBATROSS_PROGRESS_DIR": str(path / "configured"),
                "ALBATROSS_PROGRESS_VPC_ID": "vpc-1",
                "ALBATROSS_PROGRESS_INVENTORY_SET": self.config.backup_project,
                "ALBATROSS_PROGRESS_TARGET_ID": TARGET,
                "ALBATROSS_PROGRESS_INCIDENT_ID": str(incident_id),
            })
            self.assertEqual(Path(verify.args[0][3]).name, "restore-db.yml")
            self.assertTrue(json.loads(verify.args[0][-1])["db_verify_only"])
            self.assertEqual(verify.kwargs["env"], {**environment, "ALBATROSS_PROGRESS_DIR": ""})
