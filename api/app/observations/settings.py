"""Resolve monitoring labels for this stack without caching VM settings."""

import os
import re

from ..core.http import error
from ..stacks import StackConfig


def monitoring_directory() -> str:
    return os.getenv("MGMT_PROMETHEUS_SSM_DIR", "").strip()


def valid_label(value: str) -> bool:
    return not value.startswith("__") and bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value))


def prometheus_labels(stack: StackConfig | None) -> tuple[str, str, str]:
    node_label = os.getenv("MGMT_PROMETHEUS_NODE_LABEL", "").strip()
    project_label = os.getenv("MGMT_PROMETHEUS_PROJECT_LABEL", "").strip()
    project = (stack.vpc_project or stack.project) if stack else os.getenv("MGMT_AWS_PROJECT", "")
    if not project.strip() or not valid_label(node_label) or not valid_label(project_label) or node_label == project_label:
        raise error(503, "METRICS_CONFIG_MISSING", "Prometheus 노드·프로젝트 라벨을 설정하세요.")
    return node_label, project_label, project
