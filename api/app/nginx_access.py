"""Resolve browser links from the selected stack's verified state, without fetching user URLs."""  # Nginx HTTPS 접속의 용도와 사용 조건을 설명한다

import re  # Nginx HTTPS 접속에 필요한 re 모듈을 불러온다

from .stacks import NginxAccess  # stacks에서 NginxAccess을 가져온다


_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"  # Nginx HTTPS 접속의 라벨을 정한다
_ORIGIN = re.compile(rf"https://((?:{_LABEL}\.)+[a-z]{{2,63}})(?::443)?/?", re.ASCII | re.IGNORECASE)  # 출처 검사에 쓸 정규식을 미리 컴파일한다


def https_origin(value: object) -> str | None:  # Nginx HTTPS 접속의 https_origin 결과를 str | None 형식으로 반환한다
    match = _ORIGIN.fullmatch(value) if isinstance(value, str) and len(value) <= 266 else None  # 일치 결과 값을 결정할 조건을 비교한다
    if not match:  # 일치 결과 조건이 성립하지 않는 경우를 처리한다
        return None  # Nginx HTTPS 접속 결과가 없음을 반환한다
    host = match[1].lower()  # Nginx HTTPS 접속의 호스트를 정한다
    if len(host) > 253 or host.endswith((".localhost", ".local", ".internal", ".lab", ".invalid")):  # Nginx HTTPS 접속에서 항목 수가 허용 범위에 있는지 확인한다
        return None  # Nginx HTTPS 접속 결과가 없음을 반환한다
    if any(label.startswith("xn--") for label in host.split(".")):  # Nginx HTTPS 접속에서 항목 중 하나라도 조건을 만족하는지 확인한다
        try:  # Nginx HTTPS 접속 작업 중 발생할 예외를 이 범위에서 처리한다
            host.encode("ascii").decode("idna")  # Nginx HTTPS 접속에서 encode를 호출한다
        except UnicodeError:  # Nginx HTTPS 접속에서 UnicodeError을 받아 처리한다
            return None  # Nginx HTTPS 접속 결과가 없음을 반환한다
    return "https://" + host  # Nginx HTTPS 접속 처리 결과를 호출부에 반환한다


def public_output(outputs: dict, key: str) -> object:  # Nginx HTTPS 접속의 public_output 결과를 object 형식으로 반환한다
    item = outputs.get(key)  # get 호출 결과를 항목 값으로 사용한다
    if isinstance(item, dict) and item.get("sensitive", False) is False:  # Nginx HTTPS 접속 값의 자료형을 검사한다
        return item.get("value")  # get 호출 결과를 반환한다
    return None  # Nginx HTTPS 접속 결과가 없음을 반환한다


def nginx_access(  # Nginx HTTPS 접속에서 nginx_access 작업을 처리한다
    outputs: object, nodes: set[str], registrations: list[tuple[str, str]], routing: dict[str, list],  # 출력값 필드의 자료형을 지정한다
    *, terraform_only: bool,  # terraform_only를 nginx_access 처리에 사용한다
) -> dict[str, NginxAccess]:  # nginx_access 호출부에서 받을 반환 형식을 지정한다
    if not nodes or not isinstance(outputs, dict):  # Nginx HTTPS 접속 값의 자료형을 검사한다
        return {}  # Nginx HTTPS 접속 처리 결과를 호출부에 반환한다
    if terraform_only and "nginx_https_urls" in outputs:  # terraform_only 조건에 따라 Nginx HTTPS 접속 처리를 나눈다
        urls = public_output(outputs, "nginx_https_urls")  # public_output 호출 결과를 urls 값으로 사용한다
        if not isinstance(urls, dict):  # Nginx HTTPS 접속에서 예상한 자료형과 다른지 확인한다
            return {}  # Nginx HTTPS 접속 처리 결과를 호출부에 반환한다
        return {  # Nginx HTTPS 접속 처리 결과를 호출부에 반환한다
            node: NginxAccess(url=url) for node in sorted(nodes)  # 노드 값을 결정할 조건을 비교한다
            if (url := https_origin(urls.get(node)))  # URL 조건에 따라 Nginx HTTPS 접속 처리를 나눈다
        }  # nginx_access의 처리 범위를 닫는다

    url = https_origin(public_output(outputs, "public_url"))  # https_origin 호출 결과를 URL 값으로 사용한다
    if not url:  # URL 조건이 성립하지 않는 경우를 처리한다
        return {}  # Nginx HTTPS 접속 처리 결과를 호출부에 반환한다
    if terraform_only and not routing["aws_lb"] and len(nodes) == 1:  # aws_lb 값이 비교 기준과 일치하는지 확인한다
        return {next(iter(nodes)): NginxAccess(url=url)}  # Nginx HTTPS 접속 처리 결과를 호출부에 반환한다

    # The public ALB and its HTTPS default forward must own the selected web target.
    # Never give the API or a different ALB the web URL just because they share a VPC.
    host = url.removeprefix("https://")  # removeprefix 호출 결과를 호스트 값으로 사용한다
    aliases = {alias["name"].rstrip(".").lower()  # Nginx HTTPS 접속의 aliases을 정한다
               for record in routing["aws_route53_record"]  # Nginx HTTPS 접속에서 기록을 하나씩 처리한다
               if record.get("type") in {"A", "AAAA"} and record.get("fqdn", "").rstrip(".").lower() == host  # 자료형 값이 비교 기준과 일치하는지 확인한다
               for alias in record.get("alias") or []}  # Nginx HTTPS 접속에서 alias을 하나씩 처리한다
    edges = [edge for edge in routing["aws_lb"]  # edges 값을 결정할 조건을 비교한다
             if edge.get("internal") is False and edge.get("load_balancer_type") == "application"  # internal 값이 비교 기준과 일치하는지 확인한다
             and edge.get("dns_name", "").lower() in aliases]  # DNS 이름 조건도 함께 만족해야 한다
    if len(edges) != 1:  # Nginx HTTPS 접속에서 항목 수가 허용 범위에 있는지 확인한다
        return {}  # Nginx HTTPS 접속 처리 결과를 호출부에 반환한다
    edge = edges[0]  # 지정한 위치에서 외부 진입점을 읽는다
    groups = {action["target_group_arn"] for listener in routing["aws_lb_listener"]  # 그룹 목록 값을 결정할 조건을 비교한다
              if listener.get("load_balancer_arn") == edge["id"] and listener.get("protocol") == "HTTPS"  # load_balancer_arn 값이 비교 기준과 일치하는지 확인한다
              and listener.get("port") == 443 and listener.get("certificate_arn")  # 포트 조건도 함께 만족해야 한다
              for action in listener.get("default_action") or []  # Nginx HTTPS 접속에서 작업을 하나씩 처리한다
              if action.get("type") == "forward" and action.get("target_group_arn")}  # 자료형 값이 비교 기준과 일치하는지 확인한다
    if len(groups) != 1:  # Nginx HTTPS 접속에서 항목 수가 허용 범위에 있는지 확인한다
        return {}  # Nginx HTTPS 접속 처리 결과를 호출부에 반환한다
    group = next(iter(groups))  # next 호출 결과를 그룹 값으로 사용한다
    alb = public_output(outputs, "alb")  # public_output 호출 결과를 ALB 값으로 사용한다
    if not terraform_only and (not isinstance(alb, dict) or (alb.get("target_groups") or {}).get("web") != group):  # Nginx HTTPS 접속 값의 자료형을 검사한다
        return {}  # Nginx HTTPS 접속 처리 결과를 호출부에 반환한다
    endpoint = NginxAccess(url=url, edge_arn=edge["id"], group_arn=group, vpc_id=edge["vpc_id"])  # NginxAccess 호출 결과를 엔드포인트 값으로 사용한다
    return {node: endpoint for registered_group, node in registrations if registered_group == group and node in nodes}  # Nginx HTTPS 접속의 조건 충족 여부를 반환한다
