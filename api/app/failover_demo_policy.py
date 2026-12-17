"""Scope and recovery rules used by the web API and the administrator's setup command."""  # 모의 장애 허용 조건의 용도와 사용 조건을 설명한다

import hashlib  # 모의 장애 허용 조건에 필요한 hashlib 모듈을 불러온다
import json  # 모의 장애 허용 조건에 필요한 json 모듈을 불러온다
import re  # 모의 장애 허용 조건에 필요한 re 모듈을 불러온다


DOCUMENTS = {"web": "Albatross-WebFault", "api": "Albatross-ApiFault", "db": "Albatross-PostgresFault"}  # 모의 장애 허용 조건의 DOCUMENTS을 정한다
PROXY_DOCUMENT = "Albatross-ApiProxyObservation"  # 모의 장애 허용 조건의 프록시 문서를 정한다
DB_ROLES = {"db", "db_standby"}  # 모의 장애 허용 조건의 DB 역할 목록을 정한다

FIS_APPROVAL_TAG = "AlbatrossFailoverDemo"  # 모의 장애 허용 조건의 FIS_APPROVAL_TAG을 정한다
# These signatures pin the shared version-1 Command bodies in deploy/failover-demo.
# Old pause-and-restart documents must never be accepted as stop-only commands.
DOCUMENT_SIGNATURES = {  # 모의 장애 허용 조건의 DOCUMENT_SIGNATURES을 정한다
    DOCUMENTS["web"]: "c54696957a4357736aa58356fff85b183a6dd03b4cc02e77b9abf8d96105294a",  # DOCUMENTS을 모의 장애 허용 조건 처리에 사용한다
    DOCUMENTS["api"]: "0d172bfb1f91d2023cdae540b51300c5b5fc08e573dd69f908f63d20ae261183",  # DOCUMENTS을 모의 장애 허용 조건 처리에 사용한다
    DOCUMENTS["db"]: "77170dddf24a37721c486cd785e96dc8f7099d95c8f76a6250fe559f8efaf1e3",  # DOCUMENTS을 모의 장애 허용 조건 처리에 사용한다
    PROXY_DOCUMENT: "1126b5b649f175f23ad5ca0870f919bde04d5c70de8eb55c152983714164bfbc",  # 프록시 문서 필드의 자료형을 지정한다
}  # 모의 장애 허용 조건의 처리 범위를 닫는다


class DemoUnavailable(ValueError):  # 모의 장애 허용 조건 관련 데이터와 동작을 DemoUnavailable 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


def managed_instance_ids(state: dict) -> frozenset[str]:  # 모의 장애 허용 조건의 managed_instance_ids 결과를 frozenset[str] 형식으로 반환한다
    return frozenset(  # frozenset 호출 결과를 반환한다
        item["attributes"]["id"] for resource in state["resources"]  # 모의 장애 허용 조건의 각 항목을 조건에 맞춰 변환한다
        if resource["mode"] == "managed" and resource["type"] == "aws_instance"  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        for item in resource["instances"] if not item.get("deposed")  # 모의 장애 허용 조건에서 항목을 하나씩 처리한다
    )  # managed_instance_ids의 인수 구성을 마친다


def state_recovery(state: dict) -> tuple[str | None, dict[str, str]]:  # 모의 장애 허용 조건의 state_recovery 결과를 tuple[str | None, dict[str, str] 형식으로 반환한다
    # Read the public ALB certificate only. The TLS private key stays in state.
    certificate = None  # certificate 값이 아직 없음을 나타낸다
    templates = {}  # templates 항목을 모을 빈 공간을 준비한다
    for resource in state["resources"]:  # 모의 장애 허용 조건에서 리소스를 하나씩 처리한다
        if resource.get("mode") != "managed" or resource.get("module"):  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        kind = resource.get("type"), resource.get("name")  # 자료형 항목을 읽어 유형 값으로 사용한다
        for item in resource["instances"]:  # 모의 장애 허용 조건에서 항목을 하나씩 처리한다
            if item.get("deposed"):  # deposed 조건에 따라 모의 장애 허용 조건 처리를 나눈다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            attributes = item["attributes"]  # 지정한 위치에서 attributes을 읽는다
            if kind == ("tls_self_signed_cert", "lab") and item.get("index_key") == "alb":  # tls_self_signed_cert 값이 비교 기준과 일치하는지 확인한다
                certificate = attributes.get("cert_pem")  # cert_pem 항목을 읽어 certificate 값으로 사용한다
            if kind == ("aws_fis_experiment_template", "demo"):  # 유형 값이 비교 기준과 일치하는지 확인한다
                node = (attributes.get("tags") or {}).get("AlbatrossFailoverNode")  # 태그 목록 항목을 읽어 노드 값으로 사용한다
                template_id = attributes.get("id")  # ID 항목을 읽어 템플릿 ID 값으로 사용한다
                if node and isinstance(template_id, str) and re.fullmatch(r"EXT[a-zA-Z0-9]{1,61}", template_id):  # 모의 장애 허용 조건 값의 자료형을 검사한다
                    templates[node] = template_id  # templates에 키별 값을 기록한다
    return certificate, templates  # 모의 장애 허용 조건 처리 결과를 호출부에 반환한다


def matches_document(name: str, data: dict) -> bool:  # 모의 장애 허용 조건에서 document 조건을 확인한다
    try:  # 모의 장애 허용 조건 작업 중 발생할 예외를 이 범위에서 처리한다
        body = json.dumps(json.loads(data["Content"]), sort_keys=True, separators=(",", ":"))  # JSON을 해석해 본문을 얻는다
        return (  # 모의 장애 허용 조건 처리 결과를 호출부에 반환한다
            data.get("DocumentType") == "Command" and data.get("Status") == "Active"  # 모의 장애 허용 조건에서 get을 호출한다
            and data.get("DocumentVersion") == "1" and not data.get("AttachmentsContent")  # 문서 버전 조건도 함께 만족해야 한다
            and hashlib.sha256(body.encode()).hexdigest() == DOCUMENT_SIGNATURES[name]  # hashlib.sha256 조건도 함께 만족해야 한다
        )  # matches_document의 인수 구성을 마친다
    except (KeyError, TypeError, ValueError):  # 모의 장애 허용 조건에서 KeyError, TypeError, ValueError을 받아 처리한다
        return False  # 모의 장애 허용 조건 조건의 판정 결과를 거짓으로 반환한다


def verify_fis_template(template: dict, target_arn: str):  # 모의 장애 허용 조건에서 FIS 템플릿을 검증한다
    targets, actions = template.get("targets", {}), template.get("actions", {})  # 대상 목록, 작업 목록을 결과에서 나누어 받는다
    if len(targets) == 1 and len(actions) == 1:  # 모의 장애 허용 조건에서 항목 수가 허용 범위에 있는지 확인한다
        target_name, target = next(iter(targets.items()))  # 대상 이름, 대상을 결과에서 나누어 받는다
        (action,) = actions.values()  # 작업을 verify_fis_template 처리에 사용한다
        parameters = action.get("parameters", {})  # parameters을 읽고 키가 없을 때의 처리를 정한다
        if (target.get("resourceType") == "aws:ec2:instance" and target.get("selectionMode") == "ALL"  # 리소스 자료형 값이 비교 기준과 일치하는지 확인한다
                and target.get("resourceArns") == [target_arn]  # resourceArns 조건도 함께 만족해야 한다
                and not any(target.get(key) for key in ("resourceTags", "filters", "parameters"))  # 리소스 태그 목록 조건도 함께 만족해야 한다
                and action.get("actionId") == "aws:ec2:stop-instances"  # 작업 ID 조건도 함께 만족해야 한다
                and action.get("targets") == {"Instances": target_name} and not action.get("startAfter")  # 대상 목록 조건도 함께 만족해야 한다
                and isinstance(parameters, dict) and set(parameters) <= {"skipOsShutdown", "completeIfInstancesTerminated"}  # isinstance 조건도 함께 만족해야 한다
                and template.get("experimentOptions", {}).get("actionsMode", "run-all") == "run-all"  # experimentOptions 조건도 함께 만족해야 한다
                and parameters.get("skipOsShutdown", "false") == "false"  # skipOsShutdown 조건도 함께 만족해야 한다
                and parameters.get("completeIfInstancesTerminated", "false") == "false"  # completeIfInstancesTerminated 조건도 함께 만족해야 한다
                and template.get("experimentOptions", {}).get("accountTargeting", "single-account") == "single-account"):  # experimentOptions 조건도 함께 만족해야 한다
            return  # 모의 장애 허용 조건 처리를 여기서 끝낸다
    raise DemoUnavailable("선택한 EC2 한 대만 중지하는 FIS 템플릿이 필요합니다. 재기동 예약이 있는 기존 템플릿은 사용할 수 없습니다.")  # 모의 장애 허용 조건에서 DemoUnavailable를 호출부에 전달한다


def approved_fis_template(template: dict, target_arn: str) -> bool:  # 모의 장애 허용 조건에서 approved_fis_template 조건을 판정한다
    _, partition, _, _, account, _ = target_arn.split(":", 5)  # _, partition, _를 결과에서 나누어 받는다
    role_prefix = f"arn:{partition}:iam::{account}:role/"  # 역할 접두사를 현재 값에 맞춰 구성한다
    if (template.get("tags", {}).get(FIS_APPROVAL_TAG) != "true"  # 태그 목록 값이 비교 기준과 일치하는지 확인한다
            or not (template.get("roleArn") or "").startswith(role_prefix)  # 앞 조건이 거짓이면 이 조건도 검사한다
            or template.get("experimentOptions", {}).get("actionsMode", "run-all") != "run-all"):  # 앞 조건이 거짓이면 이 조건도 검사한다
        return False  # 모의 장애 허용 조건 조건의 판정 결과를 거짓으로 반환한다
    try:  # 모의 장애 허용 조건 작업 중 발생할 예외를 이 범위에서 처리한다
        verify_fis_template(template, target_arn)  # 모의 장애 허용 조건에서 verify_fis_template를 호출한다
    except DemoUnavailable:  # 모의 장애 허용 조건에서 DemoUnavailable를 받아 처리한다
        return False  # 모의 장애 허용 조건 조건의 판정 결과를 거짓으로 반환한다
    return True  # 모의 장애 허용 조건 조건의 판정 결과를 참으로 반환한다
