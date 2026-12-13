"""Shared checks for the management API and the host recovery worker."""

import re


ROLE_ACTION = {"web": "restart_nginx", "api": "restart_fastapi"}
EC2_START_ROLES = {*ROLE_ACTION, "db", "db_standby"}
INSTANCE_ID = re.compile(r"i-(?:[a-f0-9]{8}|[a-f0-9]{17})")
SERVICE_LABEL = {"web": "nginx", "api": "fastapi"}


def scoped_instance(result, instance_id, account, vpc, project, *, private_ip=None):
    matches = [
        instance
        for reservation in result.get("Reservations", [])
        if reservation.get("OwnerId") == account
        for instance in reservation.get("Instances", [])
        if instance.get("InstanceId") == instance_id and instance.get("VpcId") == vpc
        and (private_ip is None or instance.get("PrivateIpAddress") == private_ip)
    ]
    if len(matches) != 1:
        return None
    instance = matches[0]
    tags = {tag["Key"]: tag["Value"] for tag in instance.get("Tags", [])}
    role = tags.get("Role")
    if tags.get("Project") != project or role not in EC2_START_ROLES:
        return None
    return instance["State"]["Name"], role, tags


def manual_start_allowed(tags):
    return (tags.get("AutoRecover", "").lower() == "false"
            and tags.get("AlbatrossManualRecovery", "").lower() == "true")


def action_allowed(role, action):
    if action == "start_ec2":
        return role in EC2_START_ROLES
    return role in ROLE_ACTION and ROLE_ACTION[role] == action


def operation_for(state, role, tags, *, service_state="unknown", target_states=()):
    if role not in EC2_START_ROLES:
        return None, "target_unregistered"
    if state == "stopped":
        return ("start_ec2", None) if manual_start_allowed(tags) else (None, "manual_start_disabled")
    if state != "running":
        return None, "ec2_state_changing"
    if role not in ROLE_ACTION:
        return None, "ec2_already_running"
    if not target_states:
        return None, "target_health_unavailable"
    if service_state == "unhealthy" or "unhealthy" in target_states:
        return ROLE_ACTION[role], None
    if service_state == "healthy" or all(value == "healthy" for value in target_states):
        return None, "already_healthy"
    return None, "monitoring_unavailable"


def ec2_checks_ok(result, instance_id):
    return any(
        entry.get("InstanceId") == instance_id
        and entry.get("InstanceState", {}).get("Name") == "running"
        and entry.get("SystemStatus", {}).get("Status") == "ok"
        and entry.get("InstanceStatus", {}).get("Status") == "ok"
        for entry in result.get("InstanceStatuses", [])
    )
