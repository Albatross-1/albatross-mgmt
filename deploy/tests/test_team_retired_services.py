import importlib.util
import json
from pathlib import Path, PurePosixPath
from subprocess import run
import sys
from tempfile import TemporaryDirectory
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "team-retired-services.py"
SPEC = importlib.util.spec_from_file_location("team_retired_services", SCRIPT)
selector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(selector)

PROJECT = "albatross-mgmt"
PREVIOUS_FILES = ("/ops/releases/v0.1.7/compose.yaml", "/ops/releases/v0.1.7/worktree.yaml")
LEGACY_DIR = PurePosixPath("/home/team/albatross-mgmt/deploy")
LEGACY_FILES = tuple(str(LEGACY_DIR / name) for name in ("compose.yaml", "compose.ghcr.yaml", "compose.team.yaml"))


def config(*services, project=PROJECT):
    return {"name": project, "services": {name: {} for name in services}}


def container(digit, service, *, project=PROJECT, files=PREVIOUS_FILES, one_off="False", image="test:1"):
    return {
        "Id": digit * 64,
        "Name": f"/{project}-{service}-1",
        "Config": {"Image": image, "Labels": {
            selector.PROJECT: project,
            selector.SERVICE: service,
            selector.CONFIG_FILES: ",".join(files),
            selector.ONE_OFF: one_off,
            selector.CONTAINER_NUMBER: "1",
        }},
    }


class RetiredComposeServicesTests(unittest.TestCase):
    def test_only_an_owned_service_removed_from_the_candidate_is_selected(self):
        previous = config("api", "postgres", "retired", "optional")
        candidate = config("api", "postgres", "optional")
        candidate["services"]["optional"]["profiles"] = ["inactive"]
        owned = container("1", "retired")
        inventory = [
            owned,
            owned,
            container("2", "retired", project="another-project"),
            container("3", "retired", files=PREVIOUS_FILES[::-1]),
            container("4", "retired", files=(*PREVIOUS_FILES, "/personal/overlay.yaml")),
            container("5", "retired", one_off="True"),
            container("6", "optional"),
            container("7", "postgres"),
            container("8", "personal-monitor"),
            container("9", "retired", one_off=None),
            container("-", "retired"),
            {"Id": "a" * 64},
        ]
        self.assertEqual(selector.retired_containers(previous, candidate, inventory, PREVIOUS_FILES), ["1" * 64])

    def test_legacy_fallback_requires_official_files_image_and_owning_name(self):
        previous = config("postgres", "api")
        candidate = config("postgres", "api")
        grafana = "grafana/grafana:13.3.2"
        prometheus = "docker.io/prom/prometheus:v3.16.0"
        mismatched_name = container("6", "grafana", files=LEGACY_FILES, image=grafana)
        mismatched_name["Name"] = "/own-grafana"
        inventory = [
            container("1", "grafana", files=LEGACY_FILES, image=grafana),
            container("2", "prometheus", files=LEGACY_FILES, image=prometheus),
            container("3", "grafana", files=LEGACY_FILES, image="grafana/grafana:latest"),
            container("4", "grafana", files=(*LEGACY_FILES, "/personal/overlay.yaml"), image=grafana),
            container("5", "grafana", files=LEGACY_FILES[1:], image=grafana),
            mismatched_name,
            container("7", "grafana", files=LEGACY_FILES, image=grafana, project="another-project"),
            container("8", "grafana", files=LEGACY_FILES, image=grafana, one_off="True"),
            container("9", "monitoring-config", files=LEGACY_FILES, image="albatross/management-api:monitoring-config"),
        ]

        self.assertEqual(selector.retired_containers(previous, candidate, inventory, PREVIOUS_FILES), [])
        self.assertEqual(
            selector.retired_containers(previous, candidate, inventory, PREVIOUS_FILES, LEGACY_DIR),
            ["1" * 64, "2" * 64],
        )
        candidate["services"]["grafana"] = {"profiles": ["optional"]}
        self.assertEqual(
            selector.retired_containers(previous, candidate, inventory, PREVIOUS_FILES, LEGACY_DIR),
            ["2" * 64],
        )

    def test_cli_outputs_only_full_ids_and_rejects_a_project_mismatch(self):
        with TemporaryDirectory() as temp:
            previous, candidate, inventory = (Path(temp) / name for name in ("previous.json", "candidate.json", "inventory.json"))
            previous.write_text(json.dumps(config("api", "retired")), encoding="utf-8")
            candidate.write_text(json.dumps(config("api")), encoding="utf-8")
            inventory.write_text(json.dumps([container("1", "retired")]), encoding="utf-8")
            command = [sys.executable, str(SCRIPT), "select", "--previous", str(previous), "--candidate", str(candidate),
                       "--inventory", str(inventory)]
            for path in PREVIOUS_FILES:
                command.extend(("--previous-compose-file", path))
            result = run(command, capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout, "1" * 64 + "\n")
            self.assertEqual(result.stderr, "")

            candidate.write_text(json.dumps(config("api", project="different-project")), encoding="utf-8")
            result = run(command, capture_output=True, text=True, check=False, encoding="utf-8", errors="replace")
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, "")
            self.assertIn("project names must match", result.stderr)


if __name__ == "__main__":
    unittest.main()
