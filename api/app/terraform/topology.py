"""기대 구성 조회 결과를 등록 스택에 한정한다."""

from fastapi import Response, APIRouter
from ..core.http import error
from ..stacks import ExpectedTopology, selected_stack
from ..terraform_topology import dashboard_topology


router = APIRouter()


@router.get("/api/stacks/{stack_id}/expected-topology", response_model=ExpectedTopology | None)
def expected_topology(stack_id: str, response: Response) -> ExpectedTopology | None:
    stack = selected_stack(stack_id)
    response.headers["Cache-Control"] = "no-store"
    if stack is None:
        return None
    if stack.expected_topology_file is None:
        return dashboard_topology(stack)
    try:
        topology = ExpectedTopology.model_validate_json(stack.expected_topology_file.read_bytes())
        if topology.stack_id != stack_id:
            raise ValueError("Expected topology belongs to another stack")
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise error(503, "EXPECTED_TOPOLOGY_UNAVAILABLE", "스택의 Terraform 기대 구성 파일을 확인하세요.") from None
    # Static expectations describe planned resources, not verified HTTPS destinations.
    return topology.model_copy(update={"nginx_access": {}})
