"""Resolve monitoring labels for this stack without caching VM settings."""  # 지표 라벨의 용도와 사용 조건을 설명한다

import os  # 지표 라벨에 필요한 os 모듈을 불러온다
import re  # 지표 라벨에 필요한 re 모듈을 불러온다

from ..core.http import error  # core.http에서 error을 가져온다
from ..stacks import StackConfig  # stacks에서 StackConfig을 가져온다


def monitoring_directory() -> str:  # 지표 라벨의 monitoring_directory 결과를 str 형식으로 반환한다
    return os.getenv("MGMT_PROMETHEUS_SSM_DIR", "").strip()  # getenv 호출 결과를 반환한다


def valid_label(value: str) -> bool:  # 지표 라벨에서 valid_label 조건을 판정한다
    return not value.startswith("__") and bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value))  # 지표 라벨의 조건 충족 여부를 반환한다


def prometheus_labels(stack: StackConfig | None) -> tuple[str, str, str]:  # 지표 라벨의 prometheus_labels 결과를 tuple[str, str, str] 형식으로 반환한다
    node_label = os.getenv("MGMT_PROMETHEUS_NODE_LABEL", "").strip()  # 노드 라벨을 MGMT_PROMETHEUS_NODE_LABEL에서 읽는다
    project_label = os.getenv("MGMT_PROMETHEUS_PROJECT_LABEL", "").strip()  # 프로젝트 라벨을 MGMT_PROMETHEUS_PROJECT_LABEL에서 읽는다
    project = (stack.vpc_project or stack.project) if stack else os.getenv("MGMT_AWS_PROJECT", "")  # 프로젝트를 MGMT_AWS_PROJECT에서 읽는다
    if not project.strip() or not valid_label(node_label) or not valid_label(project_label) or node_label == project_label:  # project.strip 값이 비교 기준과 일치하는지 확인한다
        raise error(503, "METRICS_CONFIG_MISSING", "Prometheus 노드·프로젝트 라벨을 설정하세요.")  # 지표 라벨 처리를 중단하고 METRICS_CONFIG_MISSING 오류를 알린다
    return node_label, project_label, project  # 지표 라벨 처리 결과를 호출부에 반환한다
