"""Terraform 실행 폴더의 판정과 별개로 웹에서 다룰 수 있는 원본을 제한한다."""

import json
import re

MAX_TREE_DEPTH = 12
MAX_PATH = 1024
PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}")
# 파일 형식은 UTF-8 본문으로 확인하고 키, 데이터 덤프와 백업 사본은 열지 않는다.
PRIVATE_SUFFIX = re.compile(
    r"\.(?:multipass|jks|keystore|kdbx|gpg|asc|ovpn|p8|der|csr|crt|cer|ppk|pub|"
    r"dump|db|sqlite3?|sql|bak|backup|old|orig|sw[op]|log|zip|tar|tgz|gz|xz|bz2|7z|rar)$",
    re.I,
)
HIDDEN_ENTRIES = {"albatross-stack.json", "pyvenv.cfg", "__pycache__", "node_modules"}
PROTECTED_NAME = re.compile(
    r"(?:^|[._-])(?:tfvars|tfstate|tfplan|state|plan|env|dotenv|vault|sops|secrets?|credentials?|"
    r"passwords?|passwd|tokens?|auth|private|keys?|api[_-]?key|access[_-]?key|service[_-]?account|"
    r"certs?|ssh|pki|pem|p12|pfx|kubeconfig|id_(?:rsa|dsa|ecdsa|ed25519)|"
    r"inventory|backend[_-]?config|locks?|crash|backup[_-]?state)(?:[._-]|$)", re.I,
)
# 파일 이름이 평범한 경우에도 자주 쓰는 인증 정보와 상태·계획 내보내기를 막는다.
CREDENTIAL = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\$ANSIBLE_VAULT;|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|"
    r"\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}|"
    r"""\bvariable\s+["'](?:\w+[_-])?(?:password|token|secret|private_key|api_key)["']\s*\{[^}]*?\bdefault\s*=\s*["'][^"']+["']|"""
    r"\b[a-z][a-z0-9+.-]*://[^\s/:@]+:[^\s/@]+@",
    re.I,
)
ASSIGNMENT = re.compile(
    r"""(?i)(?<![\w.-])["']?(?:[\w.-]+[_-])?(?:passw(?:or)?d|secret(?:[_-]?access[_-]?key)?|"""
    r"""access[_-]?key(?:[_-]?id)?|token|private[_-]?key|api[_-]?key|client[_-]?secret|authorization)"""
    r"""["']?[ \t]*[:=][ \t]*["']?([^\s"',}]+)"""
)


def source_path(path: str, *, directory: bool = False) -> list[str] | None:
    parts = path.split("/")
    if len(path) > MAX_PATH or len(parts) > MAX_TREE_DEPTH + (0 if directory else 1):
        return None
    for part in parts:
        if (not PART.fullmatch(part) or part.endswith(".") or PROTECTED_NAME.search(part)
                or ".tfstate" in part.lower() or part.lower() in HIDDEN_ENTRIES):
            return None
    if not directory and PRIVATE_SUFFIX.search(parts[-1]):
        return None
    return parts


def protected_content(content: str) -> bool:
    if "\x00" in content or CREDENTIAL.search(content):
        return True
    for match in ASSIGNMENT.finditer(content):
        # Terraform, 셸, Jinja에서 값을 참조하는 템플릿은 원본으로 편집할 수 있다.
        value = match.group(1)
        if value in ("null", "...") or value.startswith(("${", "$(", "{{", "%s", "os.getenv(", "os.environ[")):
            continue
        if re.fullmatch(r"\$[A-Za-z_][\w]*", value):
            continue
        if re.match(r"(?:var|local|data|module|each|tls_private_key)\.", value):
            continue
        # Python에서 설정 파일의 행을 읽는 리스트 컴프리헨션은 상수 대입이 아니다.
        if re.match(r"\[\w+\.\w+\(", value):
            continue
        return True
    if content.lstrip().startswith("{"):
        try:
            doc = json.loads(content)
        except (ValueError, RecursionError):
            return False  # 작성 중인 HCL이나 템플릿은 완성된 JSON이 아닐 수 있다.
        if isinstance(doc, dict) and (
            {"lineage", "serial"} <= doc.keys()
            or ("format_version" in doc and any(key in doc for key in ("values", "planned_values", "resource_changes")))
            or doc.get("type") == "service_account"
        ):
            return True
    return False
