"""Settings used only for legacy ALB probes and single Prometheus installations."""  # 단일 환경의 용도와 사용 조건을 설명한다

import os  # 단일 환경에 필요한 os 모듈을 불러온다
import re  # 단일 환경에 필요한 re 모듈을 불러온다
from urllib.parse import urlsplit  # urllib.parse에서 urlsplit을 가져온다

from ..core.http import error  # core.http에서 error을 가져온다
from ..observations.settings import prometheus_labels, valid_label  # observations.settings에서 prometheus_labels, valid_label을 가져온다
from ..stacks import StackConfig  # stacks에서 StackConfig을 가져온다


def prometheus_scope(stack: StackConfig | None = None) -> tuple[str, str, str, str]:  # 단일 환경의 prometheus_scope 결과를 tuple[str, str, str, str] 형식으로 반환한다
    url = os.getenv("MGMT_PROMETHEUS_URL", "").strip()  # URL을 MGMT_PROMETHEUS_URL에서 읽는다
    try:  # 단일 환경 작업 중 발생할 예외를 이 범위에서 처리한다
        endpoint = urlsplit(url)  # urlsplit 호출 결과를 엔드포인트 값으로 사용한다
    except ValueError:  # 단일 환경에서 ValueError을 받아 처리한다
        raise error(503, "METRICS_CONFIG_MISSING", "Prometheus 주소와 노드·프로젝트 라벨을 설정하세요.") from None  # 단일 환경 처리를 중단하고 METRICS_CONFIG_MISSING 오류를 알린다
    if endpoint.scheme not in {"http", "https"} or not endpoint.netloc:  # endpoint.scheme 조건이 성립하지 않는 경우를 처리한다
        raise error(503, "METRICS_CONFIG_MISSING", "Prometheus 주소와 노드·프로젝트 라벨을 설정하세요.")  # 단일 환경 처리를 중단하고 METRICS_CONFIG_MISSING 오류를 알린다
    return url, *prometheus_labels(stack)  # 단일 환경 처리 결과를 호출부에 반환한다


def service_labels(node_label: str, project_label: str) -> tuple[str, str]:  # 단일 환경의 service_labels 결과를 tuple[str, str] 형식으로 반환한다
    metric = os.getenv("MGMT_PROMETHEUS_HEALTH_METRIC", "").strip()  # 지표를 MGMT_PROMETHEUS_HEALTH_METRIC에서 읽는다
    service_label = os.getenv("MGMT_PROMETHEUS_SERVICE_LABEL", "").strip()  # 서비스 라벨을 MGMT_PROMETHEUS_SERVICE_LABEL에서 읽는다
    if not re.fullmatch(r"[A-Za-z_:][A-Za-z0-9_:]*", metric) or not valid_label(service_label) or service_label in {node_label, project_label}:  # re.fullmatch 조건이 성립하지 않는 경우를 처리한다
        raise error(503, "HEALTH_CONFIG_MISSING", "Prometheus 서비스 상태 지표와 서비스 라벨을 설정하세요.")  # 단일 환경 처리를 중단하고 HEALTH_CONFIG_MISSING 오류를 알린다
    return metric, service_label  # 단일 환경 처리 결과를 호출부에 반환한다


def legacy_probe_settings() -> tuple[str, str, str]:  # 단일 환경의 legacy_probe_settings 결과를 tuple[str, str, str] 형식으로 반환한다
    return (os.getenv("MGMT_ALB_PROBE_ORIGIN", ""), os.getenv("MGMT_ALB_PROBE_PATHS", ""),  # 단일 환경 처리 결과를 호출부에 반환한다
            os.getenv("MGMT_ALB_PROBE_NAME", ""))  # 단일 환경에서 getenv를 호출한다
