import subprocess
import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "ansible" / "audit" / "files" / "remediate_kisa.py"
sys.path.insert(0, str(SCRIPT.parent))
try:
    from kisa_controls import CATALOG, REMEDIABLE, guide_for
    import remediate_kisa
finally:
    sys.path.pop(0)


class RemediateKisaTests(TestCase):
    def test_choices_match_supported_remediations(self):
        self.assertEqual(remediate_kisa.ACTIONABLE, (
            "U-16", "U-19", "U-20", "U-21", "U-22", "U-29",
            "WEB-04", "WEB-16", "WEB-18", "WEB-19", "D-08",
        ))

    def test_unsupported_controls_do_not_call_any_change_handler(self):
        with (
            patch.object(remediate_kisa, "change_metadata") as metadata,
            patch.object(remediate_kisa, "nginx_change") as nginx,
            patch.object(remediate_kisa, "postgres_change") as postgres,
        ):
            for code in ("U-18", "WEB-05", "D-01", "D-26"):
                with self.subTest(code=code), self.assertRaisesRegex(ValueError, code):
                    remediate_kisa.remediate(code, True)
            metadata.assert_not_called()
            nginx.assert_not_called()
            postgres.assert_not_called()

    def test_guide_marks_only_implemented_remediations(self):
        remediable = tuple(code for code in CATALOG if guide_for(code)["remediable"])
        self.assertCountEqual(remediable, remediate_kisa.ACTIONABLE)
        self.assertFalse(guide_for("WEB-06")["remediable"])

    def test_catalog_script_flags_match_remediable_controls(self):
        scripted = {code for code, entry in CATALOG.items() if entry.get("script") is True}
        self.assertSetEqual(scripted, set(REMEDIABLE))

    def test_cli_rejects_unsupported_control(self):
        for code in ("U-18", "WEB-05", "D-01", "D-26"):
            with self.subTest(code=code):
                result = subprocess.run(
                    [sys.executable, "-B", str(SCRIPT), code, "--apply"],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(result.returncode, 2)
                self.assertIn(f"invalid choice: {code!r}", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_web16_passes_expected_plan_to_nginx_handler(self):
        with patch.object(remediate_kisa, "nginx_change") as nginx:
            self.assertIs(remediate_kisa.remediate("WEB-16", True, "plan"), nginx.return_value)
            nginx.assert_called_once_with("WEB-16", True, "plan")
