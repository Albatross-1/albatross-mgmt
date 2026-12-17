"""Read-only AWS observer. It has no dependency on a browser or a successful recovery."""
import asyncio
import json
import logging
import math
from collections import defaultdict
from datetime import UTC, datetime

from fastapi import APIRouter, Response

from ..aws_clients import aws_client
from ..core.http import error, mode, no_cache
from ..inventory import Instance, collect_instance_status, describe_vpc, find_vpc, tag
from ..metrics import MAX_HEALTH_AGE_SECONDS, local_labels, matches_labels, query_prometheus
from ..monitoring_metrics import MONITOR_SERVICES, monitor_endpoints, monitor_selector
from ..stack_registration import hidden_stack_ids
from ..stack_state import api_roots, web_state_scope
from ..stacks import StackId, VpcId, load_stack_registry, selected_stack, web_registry_path
from .az_scope import bind_monitoring
from .incident_rules import SERVICES, Reading, Sample, ec2_reading
from .incident_store import IncidentLog
from .settings import monitoring_directory, prometheus_labels

router = APIRouter()
logger = logging.getLogger(__name__)
POLL_SECONDS = 15


@router.get("/api/stacks/{stack_id}/observed-incidents")
def history(stack_id: StackId, response: Response, vpc_id: VpcId | None = None):
    no_cache(response)
    stack = selected_stack(stack_id)
    if mode() != "prod" or not stack or stack.legacy:
        raise error(404, "OBSERVATIONS_UNAVAILABLE", "등록된 운영 스택에서 조회하세요.")
    return IncidentLog().history(stack, vpc_id)


def resolve_scope(stack):
    # A new web stack has no fixed VPC ID. Re-read the actual state on each poll.
    if not stack.vpc_id and stack.terraform_lineage:
        registry = web_registry_path()
        if registry is None:
            return None
        try:
            binding = web_state_scope(stack.model_dump(mode="json"), api_roots(registry))
        except (KeyError, OSError, TypeError, ValueError):
            return None  # Empty or unbound state is not evidence of an outage.
        stack = stack.model_copy(update={"vpc_id": binding.vpc_id, "vpc_owner": binding.account})
    client = aws_client("ec2", stack.region)
    vpc_id = stack.vpc_id
    if not vpc_id:
        vpc = find_vpc(client, stack.project)
        if not vpc:
            return None
        vpc_id = vpc.id
    vpc = describe_vpc(client, vpc_id)
    if not vpc or not vpc.get("OwnerId") or (stack.vpc_owner and vpc["OwnerId"] != stack.vpc_owner):
        return None
    return client, stack.model_copy(update={"vpc_id": vpc_id, "vpc_owner": vpc["OwnerId"]})


def instances(client, stack, known):
    def fetch(filters):
        for page in client.get_paginator("describe_instances").paginate(Filters=filters):
            for reservation in page["Reservations"]:
                if reservation["OwnerId"] != stack.vpc_owner:
                    continue
                for raw in reservation["Instances"]:
                    ident = raw["InstanceId"]
                    if raw.get("VpcId") != stack.vpc_id:
                        # EC2 can drop networking metadata during termination.
                        if (raw.get("VpcId") or ident not in known
                                or raw["State"]["Name"] not in {"shutting-down", "terminated"}):
                            continue
                    old = known.get(ident)
                    yield Instance(id=ident, name=tag(raw, "Name") or (old and old.name),
                                   role=tag(raw, "Role") or (old and old.role),
                                   availability_zone=raw.get("Placement", {}).get("AvailabilityZone") or
                                   (old and old.availability_zone), instance_type=raw.get("InstanceType", ""),
                                   private_ip=raw.get("PrivateIpAddress"), subnet_id=raw.get("SubnetId"),
                                   state=raw["State"]["Name"])

    found = {instance.id: instance for instance in fetch([{"Name": "vpc-id", "Values": [stack.vpc_id]}])}
    missing = sorted(known.keys() - found.keys())
    for offset in range(0, len(missing), 100):
        ids = missing[offset:offset+100]
        for node in fetch([{"Name": "instance-id", "Values": ids}]):
            if node.id in ids:
                found[node.id] = node
        for ident in ids:
            found.setdefault(ident, known[ident].model_copy(update={"state": "missing", "aws_status_checks": None}))
    return list(found.values())


def recent_percentage_samples(row, now):
    for stamp, raw in row["values"]:
        value = float(raw)
        if math.isfinite(value) and now - 120 <= stamp <= now and 0 <= value <= 100:
            yield stamp, value


def add_workload_data(monitor, az, samples, rows, now):
    # The whole AZ comes from one range selector. Deduplicate actual scrape times,
    # not the timestamps at which the management console happened to read them.
    series = defaultdict(lambda: defaultdict(set))
    for row in rows:
        labels = row["metric"]
        ident = labels.get(monitor.node_label)
        if ident not in samples or not matches_labels(labels, monitor.project_label, monitor.project, az):
            continue
        sample = samples[ident]
        if sample.node.availability_zone != az:
            continue
        metric = labels.get("__name__")
        if metric in {"cpu_usage_active", "cpu_usage_idle"} and labels.get("cpu") != "cpu-total":
            continue
        if metric == "service_health" and labels.get("service") != SERVICES.get(sample.node.role):
            continue
        for stamp, value in recent_percentage_samples(row, now):
            series[ident, metric][stamp].add(value)

    for ident, sample in samples.items():
        for metric, key in (("cpu_usage_active", "cpu"), ("cpu_usage_idle", "cpu"), ("mem_used_percent", "memory")):
            if sample.load.get(key):
                continue
            sample.load[key] = [(stamp, 100 - next(iter(readings)) if metric == "cpu_usage_idle" else next(iter(readings)))
                                for stamp, readings in series[ident, metric].items() if len(readings) == 1]
        for metric, signal in (("up", "Telegraf"), ("service_health", SERVICES.get(sample.node.role))):
            if not signal:
                continue
            for stamp, values in series[ident, metric].items():
                if values not in ({1}, {0}) or now - stamp > MAX_HEALTH_AGE_SECONDS:
                    continue
                if metric != "up" and series[ident, "up"].get(stamp) != {1}:
                    continue
                healthy = values == {1}
                code = ("up" if healthy else "down") if metric == "service_health" else (
                    "scrape_ok" if healthy else "scrape_failed")
                sample.readings.setdefault(signal, []).append(Reading(stamp, code, "Telegraf", healthy))


def observe_monitor(monitor, sample, now):
    node = sample.node
    _, endpoint = monitor.routes.zone(node.availability_zone, monitor_ids={node.id})
    rows = []
    if endpoint and node.private_ip:
        targets = monitor_endpoints(node)
        try:
            rows = query_prometheus(endpoint, "query", "matrix",
                                    {"query": "up{" + monitor_selector(targets) + "}[45s]", "limit": 20})
        except (TypeError, ValueError, LookupError, OSError):
            rows = []
        for row in rows:
            labels = row["metric"]
            job = labels.get("job")
            if job not in targets or labels.get("instance") != targets[job]:
                continue
            signal = MONITOR_SERVICES[job][0]
            for stamp, value in recent_percentage_samples(row, now):
                if value in (0, 1):
                    sample.readings.setdefault(signal, []).append(
                        Reading(stamp, "scrape_ok" if value else "scrape_failed", "Prometheus", value == 1))
    reachable = bool(sample.readings.keys() & {name for name, _ in MONITOR_SERVICES.values()})
    sample.readings["monitor_link"] = [Reading(now, "link_ok" if reachable else "link_down", "SSM", reachable)]


def telemetry(directory, stack, samples, now):
    monitor = bind_monitoring(directory, stack, stack.vpc_id, [sample.node for sample in samples.values()],
                              *prometheus_labels(stack))
    zones = defaultdict(dict)
    for sample in samples.values():
        node = sample.node
        if node.role == "monitoring" and node.availability_zone and node.state == "running":
            observe_monitor(monitor, sample, now)
        elif node.role in SERVICES and monitor.outside_scope(node) is None:
            zones[node.availability_zone][node.id] = sample
    for az, group in zones.items():
        _, endpoint = monitor.routes.zone(az, monitor_ids=monitor.monitor_ids(az))
        if not endpoint:
            continue
        names = "up|service_health|cpu_usage_active|cpu_usage_idle|mem_used_percent"
        selector = (f'{{__name__=~"{names}",cpu=~"cpu-total|",{monitor.node_label}=~{json.dumps("|".join(group))},'
                    f'{local_labels(monitor.project_label, monitor.project, az)}}}[120s]')
        try:
            rows = query_prometheus(endpoint, "query", "matrix", {"query": selector, "limit": 501})
            if len(rows) <= 500:
                add_workload_data(monitor, az, group, rows, now)
        except (TypeError, ValueError, LookupError, OSError) as exc:
            logger.warning("Incident telemetry unavailable in %s (%s)", az, type(exc).__name__)


def poll_stack(registered, store):
    resolved = resolve_scope(registered)
    if not resolved:
        return
    client, stack = resolved
    nodes = instances(client, stack, store.previous_nodes(stack))
    # The state read still proves a stop/termination when checks are unavailable.
    collect_instance_status(client, nodes)
    at = datetime.now(UTC)
    samples = {node.id: Sample(node) for node in nodes}
    for sample in samples.values():
        if reading := ec2_reading(sample.node, at.timestamp()):
            sample.readings["ec2"] = [reading]
    directory = monitoring_directory()
    if directory and samples:
        try:
            telemetry(directory, stack, samples, at.timestamp())
        except Exception as exc:
            logger.warning("Incident metrics unavailable for %s (%s)", stack.stack_id, type(exc).__name__)
    store.save(stack, list(samples.values()), at)


async def observe_incidents():
    while True:
        try:
            registry = await asyncio.to_thread(load_stack_registry)
            if registry and registry.stacks:
                store = await asyncio.to_thread(IncidentLog)
                hidden = await asyncio.to_thread(hidden_stack_ids, web_registry_path())
                # One slow or unavailable SSM route should not hold up all VPCs.
                capacity = asyncio.Semaphore(4)

                async def observe(stack):
                    async with capacity:
                        try:
                            await asyncio.to_thread(poll_stack, stack, store)
                        except Exception as exc:
                            logger.warning("Incident poll unavailable for %s (%s)", stack.stack_id, type(exc).__name__)

                await asyncio.gather(*(observe(registered_stack) for registered_stack in registry.stacks
                                       if registered_stack.vpc_mode != "terraform" and registered_stack.stack_id not in hidden))
        except Exception as exc:
            logger.warning("Incident observer unavailable (%s)", type(exc).__name__)
        await asyncio.sleep(POLL_SECONDS)
