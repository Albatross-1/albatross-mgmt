"""지정한 스택 또는 관리 VM 설정에서 AWS 조회 범위를 결정한다."""

import os
from .http import error
from ..stacks import StackConfig


def aws_scope(stack: StackConfig | None = None) -> tuple[str, str]:
    if stack:
        return stack.region, stack.project
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    project = os.getenv("MGMT_AWS_PROJECT")
    if not region or not project or not project.strip():
        raise error(503, "AWS_SCOPE_MISSING", "Terraform과 같은 AWS 리전과 MGMT_AWS_PROJECT를 설정하세요.")
    return region, project
