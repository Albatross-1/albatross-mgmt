from json import dumps
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi import Response

from app import main
from app.inventory import AwsInventory
from app.observations.monitoring_intervals import applied_monitoring_intervals
from app.stacks import StackConfig


class AppliedIntervalsTests(TestCase):
    def setUp(self):
        files = TemporaryDirectory()
        self.addCleanup(files.cleanup)
        self.root = Path(files.name).resolve()
        env = patch.dict("os.environ", MGMT_TERRAFORM_RUN_DIR=str(self.root))
        env.start()
        self.addCleanup(env.stop)
        self.stack = StackConfig(stack_id="blue", display_name="blue", project="blue", region="ap-northeast-2",
                                 vpc_mode="new", configuration_id="example", terraform_lineage=uuid4())
        self.lineage = self.root / str(self.stack.terraform_lineage)
        self.plan = {"configuration_id": "example", "plan_id": str(uuid4())}
        self.snapshot = self.lineage / ("configuration-" + self.plan["plan_id"])
        (self.snapshot / "telegraf").mkdir(parents=True)
        (self.snapshot / "monitoring").mkdir()
        self.manifest = self.lineage / "applied-configuration.json"
        self.manifest.write_text(dumps(self.plan))
        self.common = self.snapshot / "telegraf/telegraf.conf"
        self.common.write_text('[agent]\ninterval="7s"\nflush_interval="23s"\n')
        self.loki = self.snapshot / "telegraf/loki.conf.tftpl"
        self.loki.write_text('%{ endif ~}\n[[outputs.loki]]\ndomain = ${jsonencode(loki_domain)}\n')
        self.scrape = self.snapshot / "monitoring/prometheus.yml.tftpl"
        self.scrape.write_text('global:\n  scrape_interval: 11s\nscrape_configs:\n  - job_name: telegraf\n')

    def intervals(self):
        return applied_monitoring_intervals(self.stack)

    def test_inventory_scope_and_response(self):
        inventory = AwsInventory(region=self.stack.region, project=self.stack.project,
                                 collected_at="2026-12-18T01:00:00Z", vpc=None, subnets=[], instances=[])
        with (patch.object(main, "mode", return_value="prod"), patch.object(main, "ec2_client"),
              patch.object(main, "observe_vpc_inventory"), patch.object(main, "query_inventory", return_value=inventory)):
            result = main.aws_inventory(Response(), self.stack)
        self.assertEqual(result.stack_id, "blue")
        self.assertEqual(result.monitoring_intervals.model_dump(),
                         {"collection": "7s", "prometheus_scrape": "11s", "loki_flush": "23s"})

    def test_output_and_scrape_overrides(self):
        self.loki.write_text(self.loki.read_text() + '  flush_interval = "2.5s"\n')
        self.scrape.write_text(self.scrape.read_text() + '    scrape_interval: 1m30s\n')
        self.assertEqual(self.intervals().model_dump(),
                         {"collection": "7s", "prometheus_scrape": "1m30s", "loki_flush": "2.5s"})

    def test_missing_or_unresolved_is_not_a_default(self):
        self.loki.write_text('[[outputs.loki]]\nflush_interval = "${private}"')
        self.scrape.unlink()
        self.assertIsNone(self.intervals().loki_flush)
        self.assertIsNone(self.intervals().prometheus_scrape)
        self.assertEqual(self.intervals().collection, "7s")
        self.loki.unlink()
        self.assertIsNone(self.intervals().loki_flush)
        self.common.write_text('[agent]\ninterval = "0s"')
        self.assertIsNone(self.intervals().collection)
        self.common.write_text("bad input")
        self.assertIsNone(self.intervals())

    def test_unrelated_roots_and_links_are_ignored(self):
        for change in [{"configuration_id": "other"}, {"vpc_mode": "terraform"}, {"terraform_lineage": uuid4()}]:
            self.assertIsNone(applied_monitoring_intervals(self.stack.model_copy(update=change)))
        original = self.common.rename(self.root / "outside.conf")
        self.common.symlink_to(original)
        self.assertIsNone(self.intervals())
        self.manifest.write_text("bad input")
        self.assertIsNone(self.intervals())

    def test_only_a_new_applied_manifest_switches_intervals(self):
        new_plan = {**self.plan, "plan_id": str(uuid4())}
        directory = self.lineage / ("configuration-" + new_plan["plan_id"]) / "telegraf"
        directory.mkdir(parents=True)
        (directory / "telegraf.conf").write_text('[agent]\ninterval="300ms"')
        self.assertEqual(self.intervals().collection, "7s")
        self.manifest.write_text(dumps(new_plan))
        self.assertEqual(self.intervals().collection, "300ms")
