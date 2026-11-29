import json
import os
import re
from pathlib import Path
from shutil import copyfile


def ec2_scopes() -> list[tuple[str, str, str]]:
    if os.getenv("MGMT_STACKS_FILE", "").strip():
        from app.stacks import load_stack_registry

        registry = load_stack_registry()
        if registry is not None:
            return [(f"telegraf-ec2-{stack.stack_id}", stack.region, stack.project) for stack in registry.stacks]

    region = os.getenv("AWS_REGION", "")
    project = os.getenv("MGMT_AWS_PROJECT", "")
    if region and project:
        if not re.fullmatch(r"[a-z][a-z0-9-]{1,22}", project):
            raise ValueError("MGMT_AWS_PROJECT must match the Terraform Project tag format")
        return [("telegraf-ec2", region, project)]
    return []


def monitoring_config(scopes: list[tuple[str, str, str]]) -> dict:
    vmware_discovery = {
        "url": "http://api:8001/api/metrics/vmware-targets",
        "refresh_interval": "10s",
    }
    if os.getenv("MGMT_ENV", "prod") == "prod":
        vmware_discovery["authorization"] = {
            "type": "Bearer",
            "credentials_file": "/run/secrets/console-metrics-token",
        }
    jobs = [{
        "job_name": "telegraf-vmware",
        "http_sd_configs": [vmware_discovery],
    }]
    for job_name, region, project in scopes:
        jobs.append({
            "job_name": job_name,
            "ec2_sd_configs": [{
                "region": region, "port": 9273, "refresh_interval": "15s",
                "filters": [
                    {"name": "tag:Project", "values": [project]},
                    {"name": "instance-state-name", "values": ["pending", "running", "stopping", "stopped"]},
                ],
            }],
            "relabel_configs": [
                {"source_labels": ["__meta_ec2_instance_id"], "target_label": "instance_id"},
                {"source_labels": ["__meta_ec2_tag_Project"], "target_label": "project"},
            ],
        })
    return {
        "global": {"scrape_interval": "5s", "scrape_timeout": "3s", "evaluation_interval": "5s"},
        "rule_files": ["/generated/service-rules.yml"],
        "scrape_configs": jobs,
    }


def main():
    destination = Path("/generated")
    configuration = monitoring_config(ec2_scopes())
    config_file = destination / "prometheus.yml"
    config_file.write_text(json.dumps(configuration, indent=2), encoding="utf-8")
    copyfile("/monitoring/service-rules.yml", destination / "service-rules.yml")
    os.chown("/prometheus", int(os.environ["MGMT_UID"]), int(os.environ["MGMT_GID"]))


if __name__ == "__main__":
    main()
