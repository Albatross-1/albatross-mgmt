"""등록 인벤토리에서 점검할 서버와 SSH 설정을 찾는다."""

import json
import os
import time
from pathlib import Path
from pydantic import TypeAdapter
from ..audit_models import NodeId, NodeSettings, Revision
from ..audit_source import AuditUnavailable, active_source, audit_base_revision
from ..stack_state import VPC
from ..stacks import StackConfig, load_stack_registry
from .catalog import DEFAULT_AUDIT_KEY, AuditSettings


def vmware_nodes() -> dict[str, NodeSettings]:
    registry = os.getenv("MGMT_AUDIT_VMWARE_NODES")
    if not registry:
        return {}
    try:
        return TypeAdapter(dict[NodeId, NodeSettings]).validate_json(Path(registry).read_bytes())
    except (OSError, ValueError, TypeError):
        raise AuditUnavailable("VMware 노드 인벤토리 파일을 확인하세요.") from None


def automatic_audit_targets() -> dict:
    directory = os.getenv("MGMT_AUDIT_SSM_DIR", "")
    if not directory:
        return {}
    try:
        snapshot = json.loads((Path(directory) / "cce-targets.json").read_bytes())
        return snapshot["stacks"] if snapshot["version"] == 1 and isinstance(snapshot["stacks"], dict) else {}
    except (OSError, KeyError, TypeError, ValueError):
        return {}


def automatic_stack_entry(stack: StackConfig, publication: dict) -> dict | None:
    entry = publication.get(stack.stack_id)
    if not isinstance(entry, dict):
        return None
    try:
        lineage = str(stack.terraform_lineage) if stack.terraform_lineage else None
        vpc = entry["vpc_id"]
        if (not isinstance(vpc, str) or not VPC.fullmatch(vpc)
                or (entry["region"], entry["project"], entry["terraform_lineage"]) != (stack.region, stack.project, lineage)
                or not 0 <= time.time() - entry["observed_at"] <= 90):
            return None
        if "registered_vpc_id" in entry:
            if entry["registered_vpc_id"] != stack.vpc_id:
                return None
        elif stack.vpc_id not in (None, vpc):
            return None
        return entry
    except (KeyError, TypeError, ValueError):
        return None


def automatic_stack_nodes(stack: StackConfig, entry: dict | None, node_registry) -> dict[str, NodeSettings]:
    if entry is None or entry.get("conflict"):
        return {}
    try:
        vpc = entry["vpc_id"]
        nodes = node_registry.validate_python(entry["nodes"])
        directory = Path(os.environ["MGMT_AUDIT_SSM_DIR"])
        return {key: value for key, value in nodes.items() if value.ssm and not value.allow_auditd_repair
                and (value.ssm.region, value.ssm.vpc_id, value.ssm.node_id) == (stack.region, vpc, key)
                and (directory / value.ssm.socket_name).is_socket()}
    except (OSError, KeyError, TypeError, ValueError):
        return {}


def audit_nodes(stack: StackConfig | None) -> dict[str, NodeSettings]:
    node_registry = TypeAdapter(dict[NodeId, NodeSettings])
    registry = load_stack_registry()
    seen = set()
    publication = automatic_audit_targets()
    if registry is None:
        if stack is not None and not stack.legacy:
            raise AuditUnavailable("스택 등록이 변경되었습니다. 점검 대상을 다시 조회하세요.")
        location = os.getenv("MGMT_AUDIT_NODES")
        if not location:
            raise AuditUnavailable("점검 대상 인벤토리를 설정하세요.")
        nodes = node_registry.validate_json(Path(location).read_bytes())
    else:
        if stack is not None and not any((entry.stack_id, entry.project, entry.region) == (stack.stack_id, stack.project, stack.region)
                                         for entry in registry.stacks):
            raise AuditUnavailable("스택 등록이 변경되었습니다. 점검 대상을 다시 조회하세요.")
        nodes = {}
        for registered in registry.stacks:
            if registered.vpc_mode == "terraform":
                continue
            automatic = automatic_stack_entry(registered, publication)
            replaced_or_conflicted = automatic is not None and (
                automatic.get("conflict") or registered.vpc_id not in (None, automatic["vpc_id"])
            )
            current = {}
            try:
                if registered.audit_nodes_file and not replaced_or_conflicted:
                    current = node_registry.validate_json(registered.audit_nodes_file.read_bytes())
            except FileNotFoundError:
                pass
            if not current:
                current = automatic_stack_nodes(registered, automatic, node_registry)
            if seen.intersection(current):
                raise ValueError("Duplicate node identity in stack registry")
            seen.update(current)
            if stack is None or registered.stack_id == stack.stack_id:
                nodes.update(current)

    local_nodes = vmware_nodes()
    if (seen if registry else nodes.keys()) & local_nodes.keys():
        raise ValueError("Duplicate AWS and VMware node identity")
    if stack is None or (stack.includes_vmware and not (stack.vpc_id or stack.vpc_mode or stack.stack_id in publication)):
        nodes.update(local_nodes)
    return nodes


def load_settings(stack: StackConfig | None = None) -> AuditSettings:
    base_revision = audit_base_revision()
    required = {
        name: os.getenv(name)
        for name in ("MGMT_AUDIT_REPO", "MGMT_AUDIT_KNOWN_HOSTS")
    }
    if not base_revision or not all(required.values()):
        raise AuditUnavailable("점검 저장소, 고정 커밋, 대상 인벤토리와 SSH 호스트 키를 설정하세요.")
    try:
        revision = TypeAdapter(Revision).validate_python(base_revision)
        repo = Path(required["MGMT_AUDIT_REPO"]).resolve(strict=True)
        nodes = audit_nodes(stack)
        known_hosts = Path(required["MGMT_AUDIT_KNOWN_HOSTS"]).resolve(strict=True)
        private_key_value = os.getenv("MGMT_AUDIT_SSH_KEY")
        ssm_key_value = os.getenv("MGMT_AUDIT_SSM_SSH_KEY")
        ssm_key = Path(ssm_key_value).resolve() if ssm_key_value else None
        ssm_key = ssm_key if ssm_key and ssm_key.is_file() else None
        if private_key_value == DEFAULT_AUDIT_KEY and ssm_key and not Path(private_key_value).exists():
            private_key = None
        else:
            private_key = Path(private_key_value).resolve(strict=True) if private_key_value else None
        if not repo.is_dir() or not known_hosts.is_file() or (private_key is not None and not private_key.is_file()):
            raise ValueError
    except (OSError, ValueError, TypeError):
        raise AuditUnavailable("CCE 대상 인벤토리 또는 SSH 설정 파일을 확인하세요.") from None
    source = active_source(repo, revision)
    return AuditSettings(source.revision if source else revision, repo, nodes, known_hosts, private_key, source, ssm_key)
