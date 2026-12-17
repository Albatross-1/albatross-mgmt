"""Resolve browser links from the selected stack's verified state, without fetching user URLs."""

import re

from .stacks import NginxAccess


_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_ORIGIN = re.compile(rf"https://((?:{_LABEL}\.)+[a-z]{{2,63}})(?::443)?/?", re.ASCII | re.IGNORECASE)


def https_origin(value: object) -> str | None:
    match = _ORIGIN.fullmatch(value) if isinstance(value, str) and len(value) <= 266 else None
    if not match:
        return None
    host = match[1].lower()
    if len(host) > 253 or host.endswith((".localhost", ".local", ".internal", ".lab", ".invalid")):
        return None
    if any(label.startswith("xn--") for label in host.split(".")):
        try:
            host.encode("ascii").decode("idna")
        except UnicodeError:
            return None
    return "https://" + host


def public_output(outputs: dict, key: str) -> object:
    item = outputs.get(key)
    if isinstance(item, dict) and item.get("sensitive", False) is False:
        return item.get("value")
    return None


def nginx_access(
    outputs: object, nodes: set[str], registrations: list[tuple[str, str]], routing: dict[str, list],
    *, terraform_only: bool,
) -> dict[str, NginxAccess]:
    if not nodes or not isinstance(outputs, dict):
        return {}
    if terraform_only and "nginx_https_urls" in outputs:
        urls = public_output(outputs, "nginx_https_urls")
        if not isinstance(urls, dict):
            return {}
        return {
            node: NginxAccess(url=url) for node in sorted(nodes)
            if (url := https_origin(urls.get(node)))
        }

    url = https_origin(public_output(outputs, "public_url"))
    if not url:
        return {}
    if terraform_only and not routing["aws_lb"] and len(nodes) == 1:
        return {next(iter(nodes)): NginxAccess(url=url)}

    # The public ALB and its HTTPS default forward must own the selected web target.
    # Never give the API or a different ALB the web URL just because they share a VPC.
    host = url.removeprefix("https://")
    aliases = {alias["name"].rstrip(".").lower()
               for record in routing["aws_route53_record"]
               if record.get("type") in {"A", "AAAA"} and record.get("fqdn", "").rstrip(".").lower() == host
               for alias in record.get("alias") or []}
    edges = [edge for edge in routing["aws_lb"]
             if edge.get("internal") is False and edge.get("load_balancer_type") == "application"
             and edge.get("dns_name", "").lower() in aliases]
    if len(edges) != 1:
        return {}
    edge = edges[0]
    groups = {action["target_group_arn"] for listener in routing["aws_lb_listener"]
              if listener.get("load_balancer_arn") == edge["id"] and listener.get("protocol") == "HTTPS"
              and listener.get("port") == 443 and listener.get("certificate_arn")
              for action in listener.get("default_action") or []
              if action.get("type") == "forward" and action.get("target_group_arn")}
    if len(groups) != 1:
        return {}
    group = next(iter(groups))
    alb = public_output(outputs, "alb")
    if not terraform_only and (not isinstance(alb, dict) or (alb.get("target_groups") or {}).get("web") != group):
        return {}
    endpoint = NginxAccess(url=url, edge_arn=edge["id"], group_arn=group, vpc_id=edge["vpc_id"])
    return {node: endpoint for registered_group, node in registrations if registered_group == group and node in nodes}
