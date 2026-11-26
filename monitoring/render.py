import json
import os
import re
from pathlib import Path
from shutil import copyfile


def monitoring_config(region: str, project: str) -> dict:
    jobs = [{
        "job_name": "telegraf-vmware",
        "http_sd_configs": [{
            "url": "http://api:8001/api/metrics/vmware-targets",
            "refresh_interval": "10s",
        }],
    }]
    if region and project:
        if not re.fullmatch(r"[a-z][a-z0-9-]{1,22}", project):
            raise ValueError("MGMT_AWS_PROJECT must match the Terraform Project tag format")
        jobs.append({
            "job_name": "telegraf-ec2",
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
    configuration = monitoring_config(os.getenv("AWS_REGION", ""), os.getenv("MGMT_AWS_PROJECT", ""))
    config_file = destination / "prometheus.yml"
    config_file.write_text(json.dumps(configuration, indent=2), encoding="utf-8")
    copyfile("/monitoring/service-rules.yml", destination / "service-rules.yml")
    os.chown("/prometheus", int(os.environ["MGMT_UID"]), int(os.environ["MGMT_GID"]))


if __name__ == "__main__":
    main()
