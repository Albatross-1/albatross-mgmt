"""마운트된 공통 백업 원본을 읽는다. 실행 파일과 state는 각 스택에 따로 둔다."""
import os
from pathlib import Path
import stat

from lark.exceptions import LarkError

from .contracts import ExecutionError
from ..terraform_configurations import PERSISTENT_DIRECTORY, catalog_source, parse_configuration
from ..terraform_source_policy import iter_labelled_blocks, validate_meta


DATABASE_BACKUP = "database-backup"
BUCKET = "aws_s3_bucket.database"
RESOURCES = {BUCKET, "aws_s3_bucket_public_access_block.database", "aws_s3_bucket_versioning.database",
             "aws_s3_bucket_server_side_encryption_configuration.database", "aws_s3_bucket_policy.database"}
SOURCE_FILES = ("main.tf", ".terraform.lock.hcl")
MAX_SOURCE_BYTES = 1024 * 1024


def validate_backup_source(content: bytes) -> None:
    """초기화 전에 외부 백엔드, 다른 공급자, 명령 실행과 관리 범위 밖의 리소스를 거부한다."""
    try:
        document = parse_configuration(content, json_format=False)
        if document.keys() - {"terraform", "provider", "variable", "locals", "resource", "output"}:
            raise ValueError
        terraform, = document["terraform"]
        providers, = terraform["required_providers"]
        provider, = document["provider"]
        aws = provider["aws"]
        if (terraform.keys() - {"required_version", "required_providers"} or set(providers) != {"aws"}
                or providers["aws"]["source"] not in {"hashicorp/aws", "registry.terraform.io/hashicorp/aws"}
                or set(provider) != {"aws"} or aws.keys() - {"allowed_account_ids", "region", "default_tags"}
                or aws["allowed_account_ids"] != ["${var.account}"] or aws["region"] != "${var.region}"):
            raise ValueError
        addresses = []
        for kind, label, body in iter_labelled_blocks(document, "resource"):
            validate_meta(body)
            addresses.append(f"{kind}.{label}")
        if len(addresses) != len(RESOURCES) or set(addresses) != RESOURCES:
            raise ValueError
    except (LarkError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise ExecutionError("persistent_source_invalid") from None


def read_source_file(path: Path) -> bytes:
    """팀 원본에서 일반 파일만 읽고 다른 경로를 가리키는 링크는 허용하지 않는다."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError
        content = stream.read(MAX_SOURCE_BYTES + 1)
        if not content or len(content) > MAX_SOURCE_BYTES:
            raise ValueError
        return content


def read_profile(profile: str) -> dict[str, bytes]:
    """설정값은 경로가 아닌 지원하는 구성의 이름이다. 누락 시 다른 원본으로 대체하지 않는다."""
    if profile != DATABASE_BACKUP:
        raise ExecutionError("persistent_scope")
    try:
        root = catalog_source()
        if not root:
            raise ValueError
        folder = root / PERSISTENT_DIRECTORY / profile
        if folder.resolve(strict=True) != folder or not folder.is_dir():
            raise ValueError
        files = {name: read_source_file(folder / name) for name in SOURCE_FILES}
    except (OSError, ValueError, RuntimeError):
        raise ExecutionError("persistent_source_unavailable") from None
    validate_backup_source(files["main.tf"])
    return files
