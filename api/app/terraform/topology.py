"""기대 구성 조회 결과를 등록 스택에 한정한다."""  # 기대 구성 모듈의 책임을 문서화한다

from fastapi import Response, APIRouter  # fastapi에서 Response, APIRouter을 가져온다
from ..core.http import error  # core.http에서 error을 가져온다
from ..stacks import ExpectedTopology, selected_stack  # stacks에서 ExpectedTopology, selected_stack을 가져온다
from ..terraform_topology import dashboard_topology  # terraform_topology에서 dashboard_topology를 가져온다


router = APIRouter()  # 기대 구성 요청을 묶을 라우터를 만든다


@router.get("/api/stacks/{stack_id}/expected-topology", response_model=ExpectedTopology | None)  # 기대 구성의 GET 요청을 아래 함수에 연결한다
def expected_topology(stack_id: str, response: Response) -> ExpectedTopology | None:  # 기대한 인프라 구성과 실제 접속 가능한 대상을 구분한다
    stack = selected_stack(stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    if stack is None:  # 스택 값이 있는지 확인한다
        return None  # 기대 구성 결과가 없음을 반환한다
    if stack.expected_topology_file is None:  # stack.expected_topology_file 값이 있는지 확인한다
        return dashboard_topology(stack)  # dashboard_topology 호출 결과를 반환한다
    try:  # 기대 구성 작업 중 발생할 예외를 이 범위에서 처리한다
        topology = ExpectedTopology.model_validate_json(stack.expected_topology_file.read_bytes())  # model_validate_json 호출 결과를 topology 값으로 사용한다
        if topology.stack_id != stack_id:  # 기대 구성의 스택 식별자 조건을 검사한다
            raise ValueError("Expected topology belongs to another stack")  # 기대 구성에서 ValueError을 호출부에 전달한다
    except FileNotFoundError:  # 기대 구성에서 FileNotFoundError을 받아 처리한다
        return None  # 기대 구성 결과가 없음을 반환한다
    except (OSError, ValueError):  # 기대 구성에서 OSError, ValueError을 받아 처리한다
        raise error(503, "EXPECTED_TOPOLOGY_UNAVAILABLE", "스택의 Terraform 기대 구성 파일을 확인하세요.") from None  # 기대 구성 처리를 중단하고 EXPECTED_TOPOLOGY_UNAVAILABLE 오류를 알린다
    # Static expectations describe planned resources, not verified HTTPS destinations.
    return topology.model_copy(update={"nginx_access": {}})  # model_copy 호출 결과를 반환한다
