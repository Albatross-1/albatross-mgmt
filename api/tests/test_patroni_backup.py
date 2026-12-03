import os
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch


PATH = Path(__file__).resolve().parents[2] / "ansible" / "deployment" / "files" / "postgres_recovery.py"
UPLOAD = run_path(str(PATH))["upload_backup"]
BACKUP = UPLOAD.__globals__


class PatroniBackupTests(TestCase):
    def test_primary_requires_agreement_of_patroni_and_local_database(self):
        for status, state, expected in (
            (200, "f|off", True), (503, "t|on", False), (503, "f|off", None), (200, "t|on", None),
        ):
            with self.subTest(status=status, state=state):
                connection = Mock()
                connection.getresponse.return_value.status = status
                with patch.object(BACKUP["http"].client, "HTTPConnection", return_value=connection), \
                        patch.dict(BACKUP, sql=Mock(return_value=state)):
                    if expected is None:
                        with self.assertRaises(ValueError):
                            BACKUP["patroni_primary"]("10.0.0.1")
                    else:
                        self.assertIs(BACKUP["patroni_primary"]("10.0.0.1"), expected)
                connection.request.assert_called_once_with("GET", "/primary")

    def test_timer_follows_the_primary_and_never_confirms_a_demoted_writer(self):
        args = SimpleNamespace(patroni_address="10.0.0.1", region="region", project="test-project",
                               instance_id="i-abcd", database="example")
        for roles, keys, expected in (
            ([False], [], "standby_skipped"),
            ([True, True, True], ["data.dump", "manifest.json"], "success"),
            ([True, False], [], "demoted"),
            ([True, True, False], ["data.dump"], "demoted"),
        ):
            with self.subTest(roles=roles), TemporaryDirectory() as temporary:
                directory = Path(temporary)
                build = Mock(return_value=(directory / "data.dump", {"backup_id": "fixture"}))
                copy = Mock()
                with patch.dict(os.environ), patch.dict(BACKUP, build_backup=build, s3_copy=copy,
                                                        patroni_primary=Mock(side_effect=roles)):
                    if expected == "demoted":
                        with self.assertRaises(ValueError):
                            UPLOAD(args, directory, "fixture", "s3://backups/fixture")
                    else:
                        result = UPLOAD(args, directory, "fixture", "s3://backups/fixture")
                        self.assertEqual(result, {"status": expected} if expected == "standby_skipped"
                                         else {"backup_id": "fixture"})
                self.assertEqual([call.args[2].rsplit("/", 1)[1] for call in copy.call_args_list], keys)
                self.assertEqual(build.call_count, int(roles[0]))
