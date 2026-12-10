"""Scope and recovery rules used by the web API and the administrator's setup command."""

import hashlib
import json


DOCUMENTS = {"web": "Albatross-WebFailoverDemo", "api": "Albatross-ApiFailoverDemo", "db": "Albatross-DatabaseFailoverDemoTls"}
PROXY_DOCUMENT = "Albatross-ApiProxyObservation"
DB_ROLES = {"db", "db_standby"}

FIS_APPROVAL_TAG = "AlbatrossFailoverDemo"
# These signatures pin the shared version-1 Command bodies in deploy/failover-demo.
# A document with the same name alone does not establish that restart is scheduled.
DOCUMENT_SIGNATURES = {
    DOCUMENTS["web"]: "811c713d984f829754ae642b20dc865385cfaf3897a5a15e61ad35310ad3fdb5",
    DOCUMENTS["api"]: "ebaa06e4030b0e6ae2cf405a398d0d83cc06b8ced5b930d77a9cf0059c46f494",
    DOCUMENTS["db"]: "2908064520e006914b6372b1fa78dc32927e14d6fbc13b84d145d895c6b4531f",
    PROXY_DOCUMENT: "1126b5b649f175f23ad5ca0870f919bde04d5c70de8eb55c152983714164bfbc",
}


class DemoUnavailable(ValueError):
    pass


def managed_instance_ids(state: dict) -> frozenset[str]:
    return frozenset(
        item["attributes"]["id"] for resource in state["resources"]
        if resource["mode"] == "managed" and resource["type"] == "aws_instance"
        for item in resource["instances"] if not item.get("deposed")
    )


def matches_document(name: str, data: dict) -> bool:
    try:
        body = json.dumps(json.loads(data["Content"]), sort_keys=True, separators=(",", ":"))
        return (
            data.get("DocumentType") == "Command" and data.get("Status") == "Active"
            and data.get("DocumentVersion") == "1" and not data.get("AttachmentsContent")
            and hashlib.sha256(body.encode()).hexdigest() == DOCUMENT_SIGNATURES[name]
        )
    except (KeyError, TypeError, ValueError):
        return False


def verify_fis_template(template: dict, target_arn: str):
    targets, actions = template.get("targets", {}), template.get("actions", {})
    if len(targets) == 1 and len(actions) == 1:
        target_name, target = next(iter(targets.items()))
        (action,) = actions.values()
        parameters = action.get("parameters", {})
        duration = parameters.get("startInstancesAfterDuration")
        if (target.get("resourceType") == "aws:ec2:instance" and target.get("selectionMode") == "ALL"
                and target.get("resourceArns") == [target_arn]
                and not any(target.get(key) for key in ("resourceTags", "filters", "parameters"))
                and action.get("actionId") == "aws:ec2:stop-instances"
                and action.get("targets") == {"Instances": target_name} and not action.get("startAfter")
                and duration in {"PT1M", "PT2M"}
                and set(parameters) <= {"startInstancesAfterDuration", "skipOsShutdown", "completeIfInstancesTerminated"}
                and parameters.get("skipOsShutdown", "false") == "false"
                and parameters.get("completeIfInstancesTerminated", "false") == "false"
                and template.get("experimentOptions", {}).get("accountTargeting", "single-account") == "single-account"):
            return
    raise DemoUnavailable("FIS 템플릿은 이 EC2 한 대의 중지와 1~2분 뒤 재기동만 실행하도록 등록하세요.")


def approved_fis_template(template: dict, target_arn: str) -> bool:
    _, partition, _, _, account, _ = target_arn.split(":", 5)
    role_prefix = f"arn:{partition}:iam::{account}:role/"
    if (template.get("tags", {}).get(FIS_APPROVAL_TAG) != "true"
            or not (template.get("roleArn") or "").startswith(role_prefix)
            or template.get("experimentOptions", {}).get("actionsMode", "run-all") != "run-all"):
        return False
    try:
        verify_fis_template(template, target_arn)
    except DemoUnavailable:
        return False
    return True
