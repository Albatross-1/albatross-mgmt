"""지정한 스택 또는 관리 VM 설정에서 AWS 조회 범위를 결정한다."""  # AWS 조회 범위 모듈의 책임을 문서화한다

import os  # AWS 조회 범위에 필요한 os 모듈을 불러온다
from .http import error  # http에서 error을 가져온다
from ..stacks import StackConfig  # stacks에서 StackConfig을 가져온다


def aws_scope(stack: StackConfig | None = None) -> tuple[str, str]:  # AWS 조회 범위의 aws_scope 결과를 tuple[str, str] 형식으로 반환한다
    if stack:  # 스택 조건에 따라 AWS 조회 범위 처리를 나눈다
        return stack.region, stack.project  # AWS 조회 범위 처리 결과를 호출부에 반환한다
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")  # 리전을 AWS_REGION에서 읽는다
    project = os.getenv("MGMT_AWS_PROJECT")  # 프로젝트를 MGMT_AWS_PROJECT에서 읽는다
    if not region or not project or not project.strip():  # 리전 조건이 성립하지 않는 경우를 처리한다
        raise error(503, "AWS_SCOPE_MISSING", "Terraform과 같은 AWS 리전과 MGMT_AWS_PROJECT를 설정하세요.")  # AWS 조회 범위 처리를 중단하고 AWS_SCOPE_MISSING 오류를 알린다
    return region, project  # AWS 조회 범위 처리 결과를 호출부에 반환한다
