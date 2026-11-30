"""Reconcile each ALB path against its own AZ A and AZ C target health."""

import json
import os
import time
from datetime import datetime


POLL_INTERVAL_SECONDS = 3
# Leave a gap before the next scheduled invocation and room for the last AWS request.
POLL_WINDOW_SECONDS = 57
MAX_SCHEDULED_EVENT_AGE_SECONDS = 60


def desired_weights(primary, standby):
    if "healthy" in primary:
        return (100, 0)
    # Keep the current rule during registration or a dual outage.
    if all(state in {"unhealthy", "unavailable", "unhealthy.draining"} for state in primary) and "healthy" in standby:
        return (0, 100)
    return None


def target_states(client, group):
    result = client.describe_target_health(TargetGroupArn=group)
    return [
        "unavailable" if health.get("Reason") == "Target.InvalidState" else health["State"]
        for health in (target["TargetHealth"] for target in result["TargetHealthDescriptions"])
    ]


def reconcile_route(client, route):
    primary, standby = route["primary"], route["standby"]
    primary_states = target_states(client, primary)
    standby_states = [] if "healthy" in primary_states else target_states(client, standby)
    weights = desired_weights(primary_states, standby_states)
    if weights is None:
        return {"active": None, "changed": False}

    actions = client.describe_rules(RuleArns=[route["rule"]])["Rules"][0]["Actions"]
    forward = next(action["ForwardConfig"] for action in actions if action["Type"] == "forward")
    current = {item["TargetGroupArn"]: item["Weight"] for item in forward["TargetGroups"]}
    desired = dict(zip((primary, standby), weights))
    if current == desired:
        return {"active": "A" if weights[0] else "C", "changed": False}

    client.modify_rule(
        RuleArn=route["rule"],
        Actions=[{
            "Type": "forward",
            "ForwardConfig": {
                "TargetGroups": [{"TargetGroupArn": arn, "Weight": weight} for arn, weight in desired.items()]
            },
        }],
    )
    return {"active": "A" if weights[0] else "C", "changed": True}


def reconcile_all(client, routes):
    from botocore.exceptions import BotoCoreError, ClientError

    results = {}
    for service, route in routes.items():
        try:
            results[service] = reconcile_route(client, route)
        except (BotoCoreError, ClientError) as error:
            # A transient error on one path must not block reconciliation of the other.
            results[service] = {"error": str(error)}
    return results


def handler(event, context):
    import boto3
    from botocore.config import Config

    client = boto3.client("elbv2", config=Config(
        connect_timeout=1, read_timeout=2, retries={"mode": "standard", "total_max_attempts": 1},
    ))
    routes = json.loads(os.environ["ROUTES"])
    if event.get("source") != "aws.events":
        return reconcile_all(client, routes)

    # EventBridge's timestamp can lead delivery by several seconds even for a
    # regular invocation. Reject stale events, then time the window from startup.
    scheduled_at = datetime.fromisoformat(event["time"].replace("Z", "+00:00")).timestamp()
    stale = time.time() - scheduled_at >= MAX_SCHEDULED_EVENT_AGE_SECONDS
    deadline = time.monotonic() + (0 if stale else POLL_WINDOW_SECONDS)
    results = {}
    rounds = 0
    while time.monotonic() < deadline and context.get_remaining_time_in_millis() >= 9000:
        started = time.monotonic()
        results = reconcile_all(client, routes)
        rounds += 1
        for service, result in results.items():
            if result.get("changed") or "error" in result:
                print(json.dumps({service: result}))
        next_check = started + POLL_INTERVAL_SECONDS
        if next_check >= deadline:
            break
        time.sleep(max(0, next_check - time.monotonic()))

    summary = {"rounds": rounds, "last": results}
    print(json.dumps(summary))
    if any("error" in result for result in results.values()):
        raise RuntimeError("One or more ALB routes could not be reconciled in the last attempt")
    return summary
