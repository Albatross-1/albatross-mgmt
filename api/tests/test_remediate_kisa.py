import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

FILES = Path(__file__).resolve().parents[2] / "ansible" / "audit" / "files"
sys.path.insert(0, str(FILES))
try:
    import cce_fix_snapshot as fix
    import kisa_controls
    from kisa_controls import guide_for
finally:
    sys.path.pop(0)


class RemediateKisaTests(TestCase):
    def test_web_controls_require_an_approved_index(self):
        with patch.object(kisa_controls, "WEB_FIX_INDEX", {"controls": {}}):
            for code in ("WEB-04", "WEB-16", "WEB-18", "WEB-19"):
                self.assertFalse(guide_for(code)["remediable"])
        index = {"revision": "a" * 40, "controls": {"WEB-16": {"mode": "auto"}}}
        with patch.object(kisa_controls, "WEB_FIX_INDEX", index):
            self.assertEqual(guide_for("WEB-16")["fix_revision"], index["revision"])
            self.assertEqual(guide_for("WEB-16")["fix"], index["controls"]["WEB-16"])
            self.assertFalse(guide_for("WEB-04")["remediable"])

    def test_web_bundle_includes_guides_only_for_web(self):
        guide = "fix/remediation_guides.json"
        self.assertIn(guide, fix.bundle_paths("WEB-04", ()))
        for code in ("D-08", "U-01"):
            self.assertNotIn(guide, fix.bundle_paths(code, ()))

    def test_web_preview_uses_shared_result_fields(self):
        data = {
            "schema_version": 1, "contract_version": 2, "code": "WEB-16",
            "operation": "dry-run", "outcome": "would_change", "reason": "preview_completed",
            "changed": False, "rollback": "not_requested", "backup_id": None,
            "before": {"code": "WEB-16", "status": "fail", "evidence": "server_tokens on"},
            "after": None, "messages": ["변경 예정"], "changes": ["/etc/nginx/nginx.conf"],
        }
        preview = fix.validate_result(data, "WEB-16", "dry-run", 0)
        self.assertEqual(preview["outcome"], "planned")
        self.assertEqual(preview["plan"], data["changes"])
        self.assertEqual(preview["message"], "변경 예정")
        with self.assertRaises(ValueError):
            fix.validate_result(data, "WEB-16", "dry-run", 1)
