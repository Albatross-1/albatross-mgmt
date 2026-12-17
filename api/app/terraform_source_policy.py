"""Limit Terraform's executable extensions before a selectable root is initialized."""  # Terraform 소스 검사의 용도와 사용 조건을 설명한다

from pathlib import Path  # pathlib에서 Path을 가져온다
import re  # Terraform 소스 검사에 필요한 re 모듈을 불러온다

PROVIDERS = {"archive", "aws", "http", "tls"}  # Terraform 소스 검사의 PROVIDERS을 정한다
FOLDER_PROVIDERS = PROVIDERS | {"local", "random", "time", "null"}  # Terraform 소스 검사의 FOLDER_PROVIDERS을 정한다
FOLDER_AWS_DATA = {"aws_vpc", "aws_vpcs", "aws_subnet", "aws_subnets", "aws_security_group",  # Terraform 소스 검사의 폴더 AWS 데이터를 정한다
                   "aws_security_groups", "aws_route53_zone", "aws_route_table", "aws_s3_bucket",  # aws_security_groups을 Terraform 소스 검사 처리에 사용한다
                   "aws_ami_ids", "aws_acm_certificate", "aws_ec2_instance_type", "aws_key_pair"}  # aws_ami_ids을 Terraform 소스 검사 처리에 사용한다
# Local outputs must stay inside the disposable module snapshot, away from
# the backend state, provider cache, plan and executable Terraform sources.
LOCAL_OUTPUT = re.compile(r"(?:\$\{path\.(?:module|root)\}/|\./)?[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(?:pem|key|pub|crt|txt|csv)")  # 로컬 출력 검사에 쓸 정규식을 미리 컴파일한다
DECLARATIONS = {"terraform", "provider", "variable", "locals", "resource", "data", "output",  # Terraform 소스 검사의 DECLARATIONS을 정한다
                "module", "moved", "removed", "import"}  # module를 Terraform 소스 검사 처리에 사용한다
AWS_DATA = {"aws_ami", "aws_availability_zones", "aws_caller_identity", "aws_iam_policy_document",  # Terraform 소스 검사의 AWS 데이터를 정한다
            "aws_partition", "aws_region", "aws_ssm_parameter"}  # aws_partition을 Terraform 소스 검사 처리에 사용한다
EXTERNAL_VPC_RESOURCES = {  # Terraform 소스 검사의 EXTERNAL_VPC_RESOURCES을 정한다
    "aws_vpc", "aws_default_vpc", "aws_default_network_acl", "aws_default_route_table",  # AWS VPC를 Terraform 소스 검사 처리에 사용한다
    "aws_default_security_group", "aws_default_subnet", "aws_main_route_table_association",  # aws_default_security_group을 Terraform 소스 검사 처리에 사용한다
    "aws_vpc_dhcp_options_association",  # aws_vpc_dhcp_options_association을 Terraform 소스 검사 처리에 사용한다
    "aws_vpc_ipv4_cidr_block_association", "aws_vpc_ipv6_cidr_block_association",  # aws_vpc_ipv4_cidr_block_association을 Terraform 소스 검사 처리에 사용한다
}  # Terraform 소스 검사의 처리 범위를 닫는다
GENERATED_DIRS = {".git", ".terraform", ".albatross-terraform", "terraform.tfstate.d"}  # Terraform 소스 검사의 GENERATED_DIRS을 정한다
PROVIDER_REF = re.compile(r"(?:\$\{)?([a-z]+)(?:\.[a-zA-Z0-9_-]+)?\}?")  # PROVIDER_REF 검사에 쓸 정규식을 미리 컴파일한다


class UnsupportedSource(ValueError):  # Terraform 소스 검사 관련 데이터와 동작을 UnsupportedSource 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


def hcl_blocks(mapping, name):  # 단일 HCL 블록과 여러 블록을 같은 목록 형식으로 맞춘다
    value = mapping.get(name, [])  # get 호출 결과를 값 값으로 사용한다
    return value if isinstance(value, list) else [value]  # Terraform 소스 검사 처리 결과를 호출부에 반환한다


def iter_labelled_blocks(mapping, name):  # HCL 블록에서 라벨과 본문을 순서대로 꺼낸다
    for group in hcl_blocks(mapping, name):  # Terraform 소스 검사에서 그룹을 하나씩 처리한다
        for kind, entries in group.items():  # Terraform 소스 검사에서 kind, entries을 하나씩 처리한다
            for label, settings in entries.items():  # Terraform 소스 검사에서 label, settings을 하나씩 처리한다
                yield kind, label, settings  # Terraform 소스 검사 결과를 하나씩 넘기고 다음 호출을 기다린다


def provider_reference(value, allowed):  # 값, 허용된을 받아 Terraform 소스 검사의 provider_reference 작업을 처리한다
    match = PROVIDER_REF.fullmatch(value) if isinstance(value, str) else None  # 조건에 맞춰 일치 결과를 선택한다
    if not match or match[1] not in allowed:  # 일치 결과 조건이 성립하지 않는 경우를 처리한다
        raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다


def validate_meta(body, allowed):  # Terraform 소스 검사에서 validate_meta를 호출할 때 필요한 입력과 처리 순서를 정의한다
    if "provider" in body:  # Terraform 소스 검사 조건에 따라 Terraform 소스 검사 처리를 나눈다
        provider_reference(body["provider"], allowed)  # Terraform 소스 검사에서 provider_reference를 호출한다
    for block in [body, *hcl_blocks(body, "lifecycle"), *hcl_blocks(body, "dynamic")]:  # Terraform 소스 검사에서 block을 하나씩 처리한다
        if block.keys() & {"action_trigger", "connection", "provisioner", "invoke"}:  # block.keys 조건에 따라 Terraform 소스 검사 처리를 나눈다
            raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다


def validate_execution_source(document, directory: Path, root: Path, *, protect_vpc: bool = False,  # Terraform 소스 검사에서 validate_execution_source를 호출할 때 필요한 입력과 처리 순서를 정의한다
                              terraform_only: bool = False):  # Terraform 소스 검사의 terraform_only를 정한다
    allowed_providers = FOLDER_PROVIDERS if terraform_only else PROVIDERS  # 조건에 맞춰 allowed_providers을 선택한다
    if not isinstance(document, dict) or document.keys() - DECLARATIONS:  # Terraform 소스 검사에서 예상한 자료형과 다른지 확인한다
        raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다
    for terraform in hcl_blocks(document, "terraform"):  # Terraform 소스 검사에서 Terraform을 하나씩 처리한다
        if terraform.keys() - {"required_providers", "required_version"}:  # terraform.keys 조건에 따라 Terraform 소스 검사 처리를 나눈다
            raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다
        for providers in hcl_blocks(terraform, "required_providers"):  # Terraform 소스 검사에서 providers을 하나씩 처리한다
            for name, definition in providers.items():  # Terraform 소스 검사에서 name, definition을 하나씩 처리한다
                if (name not in allowed_providers or not isinstance(definition, dict)  # Terraform 소스 검사 값의 자료형을 검사한다
                        or definition.get("source") not in {f"hashicorp/{name}", f"registry.terraform.io/hashicorp/{name}"}  # 앞 조건이 거짓이면 이 조건도 검사한다
                        or definition.keys() - {"source", "version", "configuration_aliases"}):  # 앞 조건이 거짓이면 이 조건도 검사한다
                    raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다
    for group in hcl_blocks(document, "provider"):  # Terraform 소스 검사에서 그룹을 하나씩 처리한다
        for name, settings in group.items():  # Terraform 소스 검사에서 name, settings을 하나씩 처리한다
            for body in settings if isinstance(settings, list) else [settings]:  # Terraform 소스 검사에서 본문을 하나씩 처리한다
                allowed = {"alias"}  # Terraform 소스 검사의 허용된을 정한다
                if name == "aws":  # 이름 값이 비교 기준과 일치하는지 확인한다
                    allowed |= {"region", "default_tags", "ignore_tags"}  # 허용된을 validate_execution_source 처리에 사용한다
                    if terraform_only:  # terraform_only 조건에 따라 Terraform 소스 검사 처리를 나눈다
                        allowed |= {"allowed_account_ids", "forbidden_account_ids"}  # 허용된을 validate_execution_source 처리에 사용한다
                if name not in allowed_providers or body.keys() - allowed:  # 이름 조건이 성립하지 않는 경우를 처리한다
                    raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다
    for group in hcl_blocks(document, "module"):  # Terraform 소스 검사에서 그룹을 하나씩 처리한다
        for body in group.values():  # Terraform 소스 검사에서 본문을 하나씩 처리한다
            source = body.get("source")  # 원본을 읽고 키가 없을 때의 처리를 정한다
            if not isinstance(source, str) or not source.startswith(("./", "../")) or "${" in source:  # Terraform 소스 검사에서 예상한 자료형과 다른지 확인한다
                raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다
            path = (directory / source).resolve()  # Terraform 소스 검사의 경로를 정한다
            if not path.is_relative_to(root) or GENERATED_DIRS.intersection(path.relative_to(root).parts):  # path.is_relative_to 조건이 성립하지 않는 경우를 처리한다
                raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다
            for key, value in body.get("providers", {}).items():  # Terraform 소스 검사에서 key, value를 하나씩 처리한다
                provider_reference(key, allowed_providers)  # Terraform 소스 검사에서 provider_reference를 호출한다
                provider_reference(value, allowed_providers)  # Terraform 소스 검사에서 provider_reference를 호출한다
    for kind, _, body in iter_labelled_blocks(document, "resource"):  # Terraform 소스 검사에서 kind, _, body를 하나씩 처리한다
        validate_meta(body, allowed_providers)  # Terraform 소스 검사에서 validate_meta를 호출한다
        if terraform_only and (kind == "null_resource" or kind.startswith(("random_", "time_"))):  # terraform_only 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        if terraform_only and kind in {"local_file", "local_sensitive_file"}:  # terraform_only 조건에 따라 Terraform 소스 검사 처리를 나눈다
            if not LOCAL_OUTPUT.fullmatch(body.get("filename", "")) or "source" in body:  # filename 조건이 성립하지 않는 경우를 처리한다
                raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        if not (kind == "terraform_data" or kind.startswith(("aws_", "tls_"))):  # 유형 값이 비교 기준과 일치하는지 확인한다
            raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다
        if protect_vpc and kind in EXTERNAL_VPC_RESOURCES:  # protect_vpc 조건에 따라 Terraform 소스 검사 처리를 나눈다
            raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다
    for name in ("removed", "import"):  # Terraform 소스 검사에서 이름을 하나씩 처리한다
        for body in hcl_blocks(document, name):  # Terraform 소스 검사에서 본문을 하나씩 처리한다
            validate_meta(body, allowed_providers)  # Terraform 소스 검사에서 validate_meta를 호출한다
    for kind, _, body in iter_labelled_blocks(document, "data"):  # Terraform 소스 검사에서 kind, _, body를 하나씩 처리한다
        validate_meta(body, allowed_providers)  # Terraform 소스 검사에서 validate_meta를 호출한다
        if terraform_only and kind in FOLDER_AWS_DATA:  # terraform_only 조건에 따라 Terraform 소스 검사 처리를 나눈다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        if kind == "archive_file":  # 유형 값이 비교 기준과 일치하는지 확인한다
            if (body.keys() - {"count", "type", "output_path", "source"}  # body.keys 조건에 따라 Terraform 소스 검사 처리를 나눈다
                    or body.get("type") != "zip"  # 앞 조건이 거짓이면 이 조건도 검사한다
                    or body.get("output_path") not in {"${path.root}/.terraform/az-priority.zip",  # 앞 조건이 거짓이면 이 조건도 검사한다
                                                       "${path.module}/.terraform/az-priority.zip"}  # 경로를 validate_execution_source 처리에 사용한다
                    or body.get("source") != [{"content": '${file("${path.module}/az_priority.py")}',  # 앞 조건이 거짓이면 이 조건도 검사한다
                                               "filename": "az_priority.py"}]):  # filename 항목에 대응하는 값을 지정한다
                raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다
        elif kind == "aws_vpc":  # 유형 값이 비교 기준과 일치하는지 확인한다
            if not protect_vpc or body != {"id": "${var.existing_vpc_id}"}:  # protect_vpc 값이 비교 기준과 일치하는지 확인한다
                raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다
        elif kind == "http":  # 유형 값이 비교 기준과 일치하는지 확인한다
            if body.get("url") != "https://checkip.amazonaws.com" or body.keys() - {"url", "count", "lifecycle"}:  # URL 값이 비교 기준과 일치하는지 확인한다
                raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다
        elif kind not in AWS_DATA or (kind == "aws_ssm_parameter" and (  # 유형 값이 비교 기준과 일치하는지 확인한다
            not isinstance(body.get("name"), str)  # 미확인을 validate_execution_source 처리에 사용한다
            or not body["name"].startswith("/aws/service/ami-amazon-linux-latest/")  # 앞 조건이 거짓이면 이 조건도 검사한다
            or "${" in body["name"]  # 앞 조건이 거짓이면 이 조건도 검사한다
        )):  # validate_execution_source의 인수 구성을 마친다
            raise UnsupportedSource  # Terraform 소스 검사에서 UnsupportedSource를 호출부에 전달한다
