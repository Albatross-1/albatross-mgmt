"""Limit Terraform's executable extensions before a selectable root is initialized."""

from pathlib import Path
import re

PROVIDERS = {"archive", "aws", "http", "tls"}
FOLDER_PROVIDERS = PROVIDERS | {"local", "random", "time", "null"}
FOLDER_AWS_DATA = {"aws_vpc", "aws_vpcs", "aws_subnet", "aws_subnets", "aws_security_group",
                   "aws_security_groups", "aws_route53_zone", "aws_route_table", "aws_s3_bucket",
                   "aws_ami_ids", "aws_acm_certificate", "aws_ec2_instance_type", "aws_key_pair"}
# Local outputs must stay inside the disposable module snapshot, away from
# the backend state, provider cache, plan and executable Terraform sources.
LOCAL_OUTPUT = re.compile(r"(?:\$\{path\.(?:module|root)\}/|\./)?[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(?:pem|key|pub|crt|txt|csv)")
DECLARATIONS = {"terraform", "provider", "variable", "locals", "resource", "data", "output",
                "module", "moved", "removed", "import"}
AWS_DATA = {"aws_ami", "aws_availability_zones", "aws_caller_identity", "aws_iam_policy_document",
            "aws_partition", "aws_region", "aws_ssm_parameter"}
EXTERNAL_VPC_RESOURCES = {
    "aws_vpc", "aws_default_vpc", "aws_default_network_acl", "aws_default_route_table",
    "aws_default_security_group", "aws_default_subnet", "aws_main_route_table_association",
    "aws_vpc_dhcp_options_association",
    "aws_vpc_ipv4_cidr_block_association", "aws_vpc_ipv6_cidr_block_association",
}
GENERATED_DIRS = {".git", ".terraform", ".albatross-terraform", "terraform.tfstate.d"}
PROVIDER_REF = re.compile(r"(?:\$\{)?([a-z]+)(?:\.[a-zA-Z0-9_-]+)?\}?")


class UnsupportedSource(ValueError):
    pass


def hcl_blocks(mapping, name):
    value = mapping.get(name, [])
    return value if isinstance(value, list) else [value]


def iter_labelled_blocks(mapping, name):
    for group in hcl_blocks(mapping, name):
        for kind, entries in group.items():
            for label, settings in entries.items():
                yield kind, label, settings


def provider_reference(value, allowed):
    match = PROVIDER_REF.fullmatch(value) if isinstance(value, str) else None
    if not match or match[1] not in allowed:
        raise UnsupportedSource


def validate_meta(body, allowed):
    if "provider" in body:
        provider_reference(body["provider"], allowed)
    for block in [body, *hcl_blocks(body, "lifecycle"), *hcl_blocks(body, "dynamic")]:
        if block.keys() & {"action_trigger", "connection", "provisioner", "invoke"}:
            raise UnsupportedSource


def validate_execution_source(document, directory: Path, root: Path, *, protect_vpc: bool = False,
                              terraform_only: bool = False):
    allowed_providers = FOLDER_PROVIDERS if terraform_only else PROVIDERS
    if not isinstance(document, dict) or document.keys() - DECLARATIONS:
        raise UnsupportedSource
    for terraform in hcl_blocks(document, "terraform"):
        if terraform.keys() - {"required_providers", "required_version"}:
            raise UnsupportedSource
        for providers in hcl_blocks(terraform, "required_providers"):
            for name, definition in providers.items():
                if (name not in allowed_providers or not isinstance(definition, dict)
                        or definition.get("source") not in {f"hashicorp/{name}", f"registry.terraform.io/hashicorp/{name}"}
                        or definition.keys() - {"source", "version", "configuration_aliases"}):
                    raise UnsupportedSource
    for group in hcl_blocks(document, "provider"):
        for name, settings in group.items():
            for body in settings if isinstance(settings, list) else [settings]:
                allowed = {"alias"}
                if name == "aws":
                    allowed |= {"region", "default_tags", "ignore_tags"}
                    if terraform_only:
                        allowed |= {"allowed_account_ids", "forbidden_account_ids"}
                if name not in allowed_providers or body.keys() - allowed:
                    raise UnsupportedSource
    for group in hcl_blocks(document, "module"):
        for body in group.values():
            source = body.get("source")
            if not isinstance(source, str) or not source.startswith(("./", "../")) or "${" in source:
                raise UnsupportedSource
            path = (directory / source).resolve()
            if not path.is_relative_to(root) or GENERATED_DIRS.intersection(path.relative_to(root).parts):
                raise UnsupportedSource
            for key, value in body.get("providers", {}).items():
                provider_reference(key, allowed_providers)
                provider_reference(value, allowed_providers)
    for kind, _, body in iter_labelled_blocks(document, "resource"):
        validate_meta(body, allowed_providers)
        if terraform_only and (kind == "null_resource" or kind.startswith(("random_", "time_"))):
            continue
        if terraform_only and kind in {"local_file", "local_sensitive_file"}:
            if not LOCAL_OUTPUT.fullmatch(body.get("filename", "")) or "source" in body:
                raise UnsupportedSource
            continue
        if not (kind == "terraform_data" or kind.startswith(("aws_", "tls_"))):
            raise UnsupportedSource
        if protect_vpc and kind in EXTERNAL_VPC_RESOURCES:
            raise UnsupportedSource
    for name in ("removed", "import"):
        for body in hcl_blocks(document, name):
            validate_meta(body, allowed_providers)
    for kind, _, body in iter_labelled_blocks(document, "data"):
        validate_meta(body, allowed_providers)
        if terraform_only and kind in FOLDER_AWS_DATA:
            continue
        if kind == "archive_file":
            if (body.keys() - {"count", "type", "output_path", "source"}
                    or body.get("type") != "zip"
                    or body.get("output_path") not in {"${path.root}/.terraform/az-priority.zip",
                                                       "${path.module}/.terraform/az-priority.zip"}
                    or body.get("source") != [{"content": '${file("${path.module}/az_priority.py")}',
                                               "filename": "az_priority.py"}]):
                raise UnsupportedSource
        elif kind == "aws_vpc":
            if not protect_vpc or body != {"id": "${var.existing_vpc_id}"}:
                raise UnsupportedSource
        elif kind == "http":
            if body.get("url") != "https://checkip.amazonaws.com" or body.keys() - {"url", "count", "lifecycle"}:
                raise UnsupportedSource
        elif kind not in AWS_DATA or (kind == "aws_ssm_parameter" and (
            not isinstance(body.get("name"), str)
            or not body["name"].startswith("/aws/service/ami-amazon-linux-latest/")
            or "${" in body["name"]
        )):
            raise UnsupportedSource
