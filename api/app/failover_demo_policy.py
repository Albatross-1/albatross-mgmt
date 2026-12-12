"""Scope and recovery rules used by the web API and the administrator's setup command."""

import hashlib
import json
import re


DOCUMENTS = {"web": "Albatross-WebFault", "api": "Albatross-ApiFault", "db": "Albatross-PostgresFault"}
PROXY_DOCUMENT = "Albatross-ApiProxyObservation"
DB_ROLES = {"db", "db_standby"}

FIS_APPROVAL_TAG = "AlbatrossFailoverDemo"
# These signatures pin the shared version-1 Command bodies in deploy/failover-demo.
# Old pause-and-restart documents must never be accepted as stop-only commands.
DOCUMENT_SIGNATURES = {
    DOCUMENTS["web"]: "c54696957a4357736aa58356fff85b183a6dd03b4cc02e77b9abf8d96105294a",
    DOCUMENTS["api"]: "0d172bfb1f91d2023cdae540b51300c5b5fc08e573dd69f908f63d20ae261183",
    DOCUMENTS["db"]: "77170dddf24a37721c486cd785e96dc8f7099d95c8f76a6250fe559f8efaf1e3",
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


def state_recovery(state: dict) -> tuple[str | None, dict[str, str]]:
    # Read the public ALB certificate only. The TLS private key stays in state.
    certificate = None
    templates = {}
    for resource in state["resources"]:
        if resource.get("mode") != "managed" or resource.get("module"):
            continue
        kind = resource.get("type"), resource.get("name")
        for item in resource["instances"]:
            if item.get("deposed"):
                continue
            attributes = item["attributes"]
            if kind == ("tls_self_signed_cert", "lab") and item.get("index_key") == "alb":
                certificate = attributes.get("cert_pem")
            if kind == ("aws_fis_experiment_template", "demo"):
                node = (attributes.get("tags") or {}).get("AlbatrossFailoverNode")
                template_id = attributes.get("id")
                if node and isinstance(template_id, str) and re.fullmatch(r"EXT[a-zA-Z0-9]{1,61}", template_id):
                    templates[node] = template_id
    return certificate, templates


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
        if (target.get("resourceType") == "aws:ec2:instance" and target.get("selectionMode") == "ALL"
                and target.get("resourceArns") == [target_arn]
                and not any(target.get(key) for key in ("resourceTags", "filters", "parameters"))
                and action.get("actionId") == "aws:ec2:stop-instances"
                and action.get("targets") == {"Instances": target_name} and not action.get("startAfter")
                and isinstance(parameters, dict) and set(parameters) <= {"skipOsShutdown", "completeIfInstancesTerminated"}
                and template.get("experimentOptions", {}).get("actionsMode", "run-all") == "run-all"
                and parameters.get("skipOsShutdown", "false") == "false"
                and parameters.get("completeIfInstancesTerminated", "false") == "false"
                and template.get("experimentOptions", {}).get("accountTargeting", "single-account") == "single-account"):
            return
    raise DemoUnavailable("선택한 EC2 한 대만 중지하는 FIS 템플릿이 필요합니다. 재기동 예약이 있는 기존 템플릿은 사용할 수 없습니다.")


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
