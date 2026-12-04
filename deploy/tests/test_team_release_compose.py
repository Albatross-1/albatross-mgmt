import importlib.util
from pathlib import Path
import tempfile
import unittest


SPEC = importlib.util.spec_from_file_location(
    "team_release_compose", Path(__file__).resolve().parents[1] / "scripts/team-release-compose.py",
)
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


class TeamReleaseComposeTests(unittest.TestCase):
    def test_only_compose_assets_and_images_come_from_the_release(self):
        with tempfile.TemporaryDirectory() as directory:
            checkout = Path(directory) / "dev"
            ops = checkout / "deploy/ops"
            root = ops / "releases/v1.2.3/source"
            wrapper = root / "deploy/ansible/files/team_setup.py"
            wrapper.parent.mkdir(parents=True)
            wrapper.touch()
            api = {"environment": {"AWS_PROFILE": "personal"}, "volumes": [
                {"type": "bind", "source": str(checkout / "deploy/ansible/files/team_setup.py"),
                 "target": "/srv/mgmt/app/team_setup.py", "read_only": True},
                {"type": "bind", "source": str(checkout / "terraform"), "target": "/opt/albatross/team-terraform-source"},
                {"type": "bind", "source": str(ops / "aws"), "target": "/run/aws"},
            ]}
            pins = {"MGMT_API_IMAGE": "release-api"}
            overlay = release.release_overlay({"services": {"api": api}}, checkout, root, ops, pins)
            self.assertEqual(overlay, {"services": {"api": {"image": "release-api", "volumes": [
                {"type": "bind", "source": str(wrapper), "target": "/srv/mgmt/app/team_setup.py", "read_only": True},
            ]}}})

    def test_preflight_rejects_changed_aws_identity_or_state_path(self):
        config = {"services": {"api": {"environment": {"AWS_PROFILE": "manual"}, "volumes": [
            {"type": "bind", "source": "/ops/terraform", "target": "/srv/team-terraform"},
        ]}}}
        previous = [{"service": "api", "environment": ["AWS_PROFILE=manual"], "mounts": [
            {"Type": "bind", "Source": "/ops/terraform", "Destination": "/srv/team-terraform"},
        ]}]
        release.verify_continuity(config, previous)
        config["services"]["api"]["environment"]["AWS_PROFILE"] = "albatross-team"
        with self.assertRaisesRegex(ValueError, "AWS_PROFILE"):
            release.verify_continuity(config, previous)
        config["services"]["api"]["volumes"][0]["source"] = "/other/terraform"
        with self.assertRaisesRegex(ValueError, "/srv/team-terraform"):
            release.verify_continuity(config, previous)
