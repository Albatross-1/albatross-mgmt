"""Identify DB backups that a web destroy preserves and a later Plan can reuse."""  # 백업 버킷 보존의 용도와 사용 조건을 설명한다

import json  # 백업 버킷 보존에 필요한 json 모듈을 불러온다
from dataclasses import dataclass  # dataclasses에서 dataclass을 가져온다

from botocore.config import Config  # botocore.config에서 Config을 가져온다
from botocore.exceptions import ClientError  # botocore.exceptions에서 ClientError을 가져온다

from .ansible_workflow import BUCKET_NAME, registered_backup_bucket  # ansible_workflow에서 BUCKET_NAME, registered_backup_bucket을 가져온다

RETAINED_BUCKET_VARIABLE = "albatross_retained_db_backup_bucket"  # 백업 버킷 보존의 RETAINED_BUCKET_VARIABLE를 정한다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class BackupRetention:  # 백업 버킷 보존 관련 데이터와 동작을 BackupRetention 클래스에 모은다
    buckets: frozenset[str]  # buckets 필드의 자료형을 지정한다
    backup_addresses: frozenset[str]  # 백업 주소 목록 필드의 자료형을 지정한다
    other_addresses: frozenset[str]  # other_addresses 필드의 자료형을 지정한다


def instance_address(resource: dict, instance: dict) -> str:  # 백업 버킷 보존의 instance_address 결과를 str 형식으로 반환한다
    address = f"{resource['type']}.{resource['name']}"  # 주소를 현재 값에 맞춰 구성한다
    if module := resource.get("module"):  # module 조건에 따라 백업 버킷 보존 처리를 나눈다
        address = f"{module}.{address}"  # 주소를 현재 값에 맞춰 구성한다
    if (index := instance.get("index_key")) is not None:  # 순번 키 값이 있는지 확인한다
        # Terraform parses the quoted index as HCL, including interpolation escapes.
        if isinstance(index, str):  # 백업 버킷 보존 값의 자료형을 검사한다
            index = index.replace("${", "$${").replace("%{", "%%{")  # replace 호출 결과를 순번 값으로 사용한다
        address += f"[{json.dumps(index, ensure_ascii=False)}]"  # 주소를 instance_address 처리에 사용한다
    return address  # 주소를 호출부에 반환한다


def retained_bucket_exists(session, bucket: str, region: str) -> bool:  # 백업 버킷 보존에서 retained_bucket_exists 조건을 판정한다
    options = Config(connect_timeout=5, read_timeout=5, retries={"total_max_attempts": 2})  # Config 호출 결과를 옵션 값으로 사용한다
    owner = session.client("sts", region_name=region, config=options).get_caller_identity()["Account"]  # client 호출 결과를 소유자 값으로 사용한다
    s3 = session.client("s3", region_name=region, config=options)  # client 호출 결과를 S3 값으로 사용한다
    try:  # 백업 버킷 보존 작업 중 발생할 예외를 이 범위에서 처리한다
        response = s3.head_bucket(Bucket=bucket, ExpectedBucketOwner=owner)  # head_bucket 호출 결과를 응답 값으로 사용한다
    except ClientError as exc:  # 백업 버킷 보존에서 ClientError을 받아 처리한다
        metadata = exc.response["ResponseMetadata"]  # 지정한 위치에서 메타데이터를 읽는다
        # S3 reports a bucket's region even when access is denied. Only an absent bucket can be replaced.
        if metadata["HTTPStatusCode"] == 404 and not metadata.get("HTTPHeaders", {}).get("x-amz-bucket-region"):  # HTTPStatusCode 값이 비교 기준과 일치하는지 확인한다
            return False  # 백업 버킷 보존 조건의 판정 결과를 거짓으로 반환한다
        raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
    observed_region = response.get("BucketRegion") or response["ResponseMetadata"]["HTTPHeaders"].get("x-amz-bucket-region")  # 버킷 리전 항목을 읽어 관측 리전 값으로 사용한다
    if observed_region != region:  # 관측 리전 값이 비교 기준과 일치하는지 확인한다
        raise ValueError("Retained bucket is outside the stack region")  # 백업 버킷 보존에서 ValueError을 호출부에 전달한다
    return True  # 백업 버킷 보존 조건의 판정 결과를 참으로 반환한다


def backup_retention(state: dict, project: str, region: str) -> BackupRetention:  # 백업 버킷 보존의 backup_retention 결과를 BackupRetention 형식으로 반환한다
    registered = registered_backup_bucket(state, project, region)  # registered_backup_bucket 호출 결과를 등록된 값으로 사용한다
    entries = [  # 백업 버킷 보존의 entries을 정한다
        (resource, instance, instance.get("attributes") or {})  # 리소스를 backup_retention 처리에 사용한다
        for resource in state["resources"] if resource["mode"] == "managed"  # 백업 버킷 보존에서 리소스를 하나씩 처리한다
        for instance in resource["instances"]  # 백업 버킷 보존에서 인스턴스를 하나씩 처리한다
    ]  # backup_retention의 값 구성을 마친다
    buckets = set()  # buckets 항목을 모을 빈 공간을 준비한다
    for resource, _, attributes in entries:  # 백업 버킷 보존에서 resource, _, attributes을 하나씩 처리한다
        if resource["type"] != "aws_s3_bucket":  # 자료형 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        name = attributes.get("id")  # ID 항목을 읽어 이름 값으로 사용한다
        if not isinstance(name, str) or not BUCKET_NAME.fullmatch(name):  # 백업 버킷 보존에서 예상한 자료형과 다른지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        tags = attributes.get("tags_all") or attributes.get("tags") or {}  # tags_all 항목을 읽어 태그 목록 값으로 사용한다
        # A previous partial destroy can remove the recovery output while leaving the tagged bucket.
        tagged = (resource["name"] == "database"  # tagged 값을 결정할 조건을 비교한다
                  and (name.startswith(f"{project}-db-") or tags.get("AlbatrossDatabaseBackup") == "true")  # AlbatrossDatabaseBackup 조건도 함께 만족해야 한다
                  and tags.get("Project") == project and tags.get("Name") == f"{project}-database-backups")  # 프로젝트 조건도 함께 만족해야 한다
        if name == registered or tagged:  # 이름 값이 비교 기준과 일치하는지 확인한다
            buckets.add(name)  # buckets에 항목을 추가한다

    backups, others = set(), set()  # 백업 목록, others을 결과에서 나누어 받는다
    for resource, instance, attributes in entries:  # 백업 버킷 보존에서 resource, instance, attributes을 하나씩 처리한다
        kind = resource["type"]  # 지정한 위치에서 유형을 읽는다
        address = instance_address(resource, instance)  # instance_address 호출 결과를 주소 값으로 사용한다
        if kind == "aws_s3_bucket":  # 유형 값이 비교 기준과 일치하는지 확인한다
            keep = attributes.get("id") in buckets  # ID 항목을 읽어 keep 값으로 사용한다
        elif kind.startswith("aws_s3_bucket_") or kind in {"aws_s3_object", "aws_s3_object_copy"}:  # kind.startswith 조건에 따라 백업 버킷 보존 처리를 나눈다
            keep = attributes.get("bucket") in buckets  # 버킷 항목을 읽어 keep 값으로 사용한다
        else:  # 백업 버킷 보존에서 앞 조건에 해당하지 않는 경우를 처리한다
            keep = False  # keep을 거짓으로 설정한다
        (backups if keep else others).add(address)  # 백업 목록을 backup_retention 처리에 사용한다

    return BackupRetention(frozenset(buckets), frozenset(backups), frozenset(others))  # BackupRetention 호출 결과를 반환한다
