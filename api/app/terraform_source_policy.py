"""Limit Terraform's executable extensions before a selectable root is initialized."""

from pathlib import Path
import re

PROVIDERS = {"archive", "aws", "http", "tls"}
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
PROVIDER_REF = re.compile(r"(?:\$\{)?(archive|aws|http|tls)(?:\.[a-zA-Z0-9_-]+)?\}?")


class UnsupportedSource(ValueError):
    pass


def blocks(mapping, name):
    value = mapping.get(name, [])
    return value if isinstance(value, list) else [value]


def labelled(mapping, name):
    for group in blocks(mapping, name):
        for kind, entries in group.items():
            for label, settings in entries.items():
                yield kind, label, settings


def provider_reference(value):
    if not isinstance(value, str) or not PROVIDER_REF.fullmatch(value):
        raise UnsupportedSource


def validate_meta(body):
    if "provider" in body:
        provider_reference(body["provider"])
    for block in [body, *blocks(body, "lifecycle"), *blocks(body, "dynamic")]:
        if block.keys() & {"action_trigger", "connection", "provisioner", "invoke"}:
            raise UnsupportedSource


def validate_execution_source(document, directory: Path, root: Path, *, protect_vpc: bool = False):
    if not isinstance(document, dict) or document.keys() - DECLARATIONS:
        raise UnsupportedSource
    for terraform in blocks(document, "terraform"):
        if terraform.keys() - {"required_providers", "required_version"}:
            raise UnsupportedSource
        for providers in blocks(terraform, "required_providers"):
            for name, definition in providers.items():
                if (name not in PROVIDERS or not isinstance(definition, dict)
                        or definition.get("source") not in {f"hashicorp/{name}", f"registry.terraform.io/hashicorp/{name}"}
                        or definition.keys() - {"source", "version", "configuration_aliases"}):
                    raise UnsupportedSource
    for group in blocks(document, "provider"):
        for name, settings in group.items():
            for body in settings if isinstance(settings, list) else [settings]:
                allowed = {"alias"}
                if name == "aws":
                    allowed |= {"region", "default_tags", "ignore_tags"}
                if name not in PROVIDERS or body.keys() - allowed:
                    raise UnsupportedSource
    for group in blocks(document, "module"):
        for body in group.values():
            source = body.get("source")
            if not isinstance(source, str) or not source.startswith(("./", "../")) or "${" in source:
                raise UnsupportedSource
            path = (directory / source).resolve()
            if not path.is_relative_to(root) or GENERATED_DIRS.intersection(path.relative_to(root).parts):
                raise UnsupportedSource
            for key, value in body.get("providers", {}).items():
                provider_reference(key)
                provider_reference(value)
    for kind, _, body in labelled(document, "resource"):
        if not (kind == "terraform_data" or kind.startswith(("aws_", "tls_"))):
            raise UnsupportedSource
        validate_meta(body)
        if protect_vpc and kind in EXTERNAL_VPC_RESOURCES:
            raise UnsupportedSource
    for name in ("removed", "import"):
        for body in blocks(document, name):
            validate_meta(body)
    for kind, _, body in labelled(document, "data"):
        validate_meta(body)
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
