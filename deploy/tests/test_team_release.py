import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "team-release.py"
SPEC = importlib.util.spec_from_file_location("team_release", SCRIPT)
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


def package(digit="a"):
    return "".join(
        f"{key}=ghcr.io/albatross-1/{image}@sha256:{digit * 64}\n"
        for key, image in (
            ("MGMT_FE_IMAGE", "albatross-mgmt-web"),
            ("MGMT_API_IMAGE", "albatross-mgmt-api"),
            ("MGMT_WORKER_IMAGE", "albatross-mgmt-api"),
            ("MGMT_ANSIBLE_IMAGE", "albatross-mgmt-api"),
        )
    )


class ManifestTests(unittest.TestCase):
    def test_origin_accepts_official_https_and_ssh_only(self):
        for url in (
            "https://github.com/Albatross-1/albatross-mgmt.git",
            "git@github.com:Albatross-1/albatross-mgmt.git",
            "ssh://git@github.com/Albatross-1/albatross-mgmt",
        ):
            with self.subTest(url=url):
                self.assertIsNotNone(release.ORIGIN.fullmatch(url))
        for url in (
            "https://github.com/other/albatross-mgmt.git",
            "https://github.com.evil.test/Albatross-1/albatross-mgmt",
            "https://token@github.com/Albatross-1/albatross-mgmt",
        ):
            with self.subTest(url=url):
                self.assertIsNone(release.ORIGIN.fullmatch(url))

    def test_package_rejects_mutable_missing_or_unrelated_references(self):
        valid = package()
        self.assertEqual(set(release.parse_package(valid)), set(release.IMAGE_PACKAGES))
        for content in (
            valid.replace("@sha256:" + "a" * 64, ":latest"),
            valid.replace("albatross-mgmt-web", "albatross-mgmt-api"),
            "\n".join(valid.splitlines()[:-1]),
            valid + "AWS_PROFILE=overwritten\n",
            valid + valid.splitlines()[0] + "\n",
        ):
            with self.assertRaises(release.ReleaseError):
                release.parse_package(content)


@unittest.skipUnless(shutil.which("git"), "Git is required to verify archive staging")
class ReleaseStagingTests(unittest.TestCase):
    @staticmethod
    def git(directory, *arguments):
        return subprocess.run(
            ["git", "-C", str(directory), *arguments],
            check=True, encoding="utf-8", capture_output=True,
        ).stdout.strip()

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.publisher = self.base / "publisher"
        self.publisher.mkdir()
        self.git(self.publisher, "init", "--initial-branch=main")
        self.git(self.publisher, "config", "user.name", "Team Update Tests")
        self.git(self.publisher, "config", "user.email", "team-update@example.test")
        self.git(self.publisher, "config", "commit.gpgsign", "false")
        self.git(self.publisher, "config", "tag.gpgsign", "false")
        (self.publisher / ".gitignore").write_text("deploy/.env\n", encoding="utf-8")
        for name in release.REQUIRED_FILES:
            self.write_source(name, "v0.1.8 source\n")
        self.write_source("db/sql/00_audit_schema.sql", "SELECT 1;\n")
        self.publish("v0.1.8", package())
        self.checkout = self.base / "checkout"
        self.git(self.base, "clone", "--branch", "main", str(self.publisher), str(self.checkout))
        self.git(self.checkout, "switch", "-c", "developer-branch")
        (self.checkout / "deploy/compose.yaml").write_text("developer checkout\n", encoding="utf-8")
        (self.checkout / "deploy/.env").write_text("AWS_PROFILE=developer\n", encoding="utf-8")
        self.ops = self.base / "existing-ops"
        self.ops.mkdir()
        (self.ops / "data").write_text("existing local state\n", encoding="utf-8")
        # Local Git replaces the official transport here so these tests need no network.
        origin = patch.object(release, "check_origin")
        origin.start()
        self.addCleanup(origin.stop)

    def write_source(self, name, content):
        path = self.publisher / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def publish(self, version, manifest):
        self.write_source("deploy/releases/team-version", version + "\n")
        self.write_source(f"deploy/releases/{version}.env", manifest)
        self.git(self.publisher, "add", ".")
        self.git(self.publisher, "commit", "-m", version)
        self.git(self.publisher, "tag", version)

    def test_stages_release_without_changing_branch_or_local_files(self):
        original = self.git(self.checkout, "status", "--porcelain")
        staged = release.stage(self.checkout, self.ops)
        self.assertEqual(staged["version"], "v0.1.8")
        source = Path(staged["root"])
        self.assertEqual((source / "deploy/compose.yaml").read_text(), "v0.1.8 source\n")
        self.assertFalse((source / "deploy/.env").exists())
        self.assertEqual(staged["ansible_image"], release.parse_package(package())[release.ANSIBLE_IMAGE])
        self.assertNotIn(release.ANSIBLE_IMAGE, Path(staged["image_file"]).read_text())
        if os.name == "posix":
            self.assertEqual(Path(staged["image_file"]).stat().st_mode & 0o777, 0o600)
        self.assertEqual(release.stage(self.checkout, self.ops), staged)
        self.assertEqual(self.git(self.checkout, "branch", "--show-current"), "developer-branch")
        self.assertEqual(self.git(self.checkout, "status", "--porcelain"), original)
        self.assertEqual((self.checkout / "deploy/.env").read_text(), "AWS_PROFILE=developer\n")
        self.assertEqual((self.ops / "data").read_text(), "existing local state\n")

    @unittest.skipUnless(os.name == "posix", "Container bind-mount modes are POSIX permissions")
    def test_container_uid_can_read_bundled_sql_with_private_umask(self):
        previous_umask = os.umask(0o077)
        try:
            staged = release.stage(self.checkout, self.ops)
        finally:
            os.umask(previous_umask)
        source = Path(staged["root"])
        self.assertEqual(source.parent.stat().st_mode & 0o777, 0o700)
        for relative in ("db/sql", "deploy/scripts"):
            self.assertEqual((source / relative).stat().st_mode & 0o777, 0o755)
        self.assertEqual((source / "db/sql/00_audit_schema.sql").stat().st_mode & 0o004, 0o004)

        (source / "db/sql").chmod(0o700)
        self.assertEqual(release.stage(self.checkout, self.ops), staged)
        self.assertEqual((source / "db/sql").stat().st_mode & 0o777, 0o755)

    def test_new_version_leaves_prior_source_and_rejects_rewritten_package(self):
        first = release.stage(self.checkout, self.ops)
        self.write_source("deploy/compose.yaml", "v0.1.9 source\n")
        self.publish("v0.1.9", package("b"))
        staged = release.stage(self.checkout, self.ops)
        self.assertEqual(staged["version"], "v0.1.9")
        self.assertEqual((Path(staged["root"]) / "deploy/compose.yaml").read_text(), "v0.1.9 source\n")
        self.assertEqual((Path(first["root"]) / "deploy/compose.yaml").read_text(), "v0.1.8 source\n")
        self.assertEqual(release.stage(self.checkout, self.ops, version="v0.1.8"), first)
        self.write_source("deploy/releases/v0.1.9.env", package("c"))
        self.git(self.publisher, "add", ".")
        self.git(self.publisher, "commit", "-m", "try to replace image pins")
        with self.assertRaisesRegex(release.ReleaseError, "고정 이미지가 바뀌었습니다"):
            release.stage(self.checkout, self.ops)
        self.assertEqual(Path(staged["image_file"]).read_text().count("b" * 64), 3)

    def test_missing_release_worker_leaves_prior_source_intact(self):
        first = release.stage(self.checkout, self.ops)
        self.git(self.publisher, "rm", "deploy/scripts/ansible-web-worker.py")
        self.publish("v0.1.9", package("b"))
        with self.assertRaisesRegex(release.ReleaseError, "호스트 실행기 파일"):
            release.stage(self.checkout, self.ops)
        self.assertFalse((self.ops / "releases/v0.1.9").exists())
        self.assertEqual((Path(first["root"]) / "deploy/compose.yaml").read_text(), "v0.1.8 source\n")

    def test_moved_tag_cannot_replace_prepared_release(self):
        first = release.stage(self.checkout, self.ops)
        self.write_source("deploy/compose.yaml", "moved tag source\n")
        self.git(self.publisher, "add", ".")
        self.git(self.publisher, "commit", "-m", "try to replace released source")
        self.git(self.publisher, "tag", "--force", "v0.1.8")
        with self.assertRaisesRegex(release.ReleaseError, "Git fetch"):
            release.stage(self.checkout, self.ops)
        self.assertEqual((Path(first["root"]) / "deploy/compose.yaml").read_text(), "v0.1.8 source\n")

    def test_explicit_package_requires_matching_version(self):
        local = self.base / "v0.1.8.env"
        local.write_text(package(), encoding="utf-8")
        with self.assertRaisesRegex(release.ReleaseError, "파일 이름과"):
            release.stage(self.checkout, self.ops, version="v0.1.9", package=local)
        self.assertEqual(release.stage(self.checkout, self.ops, version="v0.1.8", package=local)["version"], "v0.1.8")


if __name__ == "__main__":
    unittest.main()
