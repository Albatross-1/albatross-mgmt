"""Settings used only for legacy ALB probes and single Prometheus installations."""

import os
import re
from urllib.parse import urlsplit

from ..core.http import error
from ..observations.settings import prometheus_labels, valid_label
from ..stacks import StackConfig


def prometheus_scope(stack: StackConfig | None = None) -> tuple[str, str, str, str]:
    url = os.getenv("MGMT_PROMETHEUS_URL", "").strip()
    try:
        endpoint = urlsplit(url)
    except ValueError:
        raise error(503, "METRICS_CONFIG_MISSING", "Prometheus 주소와 노드·프로젝트 라벨을 설정하세요.") from None
    if endpoint.scheme not in {"http", "https"} or not endpoint.netloc:
        raise error(503, "METRICS_CONFIG_MISSING", "Prometheus 주소와 노드·프로젝트 라벨을 설정하세요.")
    return url, *prometheus_labels(stack)


def service_labels(node_label: str, project_label: str) -> tuple[str, str]:
    metric = os.getenv("MGMT_PROMETHEUS_HEALTH_METRIC", "").strip()
    service_label = os.getenv("MGMT_PROMETHEUS_SERVICE_LABEL", "").strip()
    if not re.fullmatch(r"[A-Za-z_:][A-Za-z0-9_:]*", metric) or not valid_label(service_label) or service_label in {node_label, project_label}:
        raise error(503, "HEALTH_CONFIG_MISSING", "Prometheus 서비스 상태 지표와 서비스 라벨을 설정하세요.")
    return metric, service_label


def legacy_probe_settings() -> tuple[str, str, str]:
    return (os.getenv("MGMT_ALB_PROBE_ORIGIN", ""), os.getenv("MGMT_ALB_PROBE_PATHS", ""),
            os.getenv("MGMT_ALB_PROBE_NAME", ""))
