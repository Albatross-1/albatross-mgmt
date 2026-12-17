"""Terraform이 실행한 Ansible의 출력만 리소스별로 구분해 콘솔에 전달한다."""

import re
from collections.abc import Callable

from ..deployment_console import ANSI, SENSITIVE_FIELD, DashboardConsole

# 인덱스 원문은 동시에 실행되는 프로세스를 구분할 때만 쓴다.
STRING_INDEX = re.compile(r'\["(?:[^"\\]|\\.)*"\]')
INDEX = rf"(?:\[\d+\]|{STRING_INDEX.pattern})?"
ADDRESS = rf"(?:module\.[\w-]+{INDEX}\.)*[\w-]+\.[\w-]+{INDEX}"
LOCAL_EXEC = re.compile(rf"({ADDRESS}) \(local-exec\): ?(.*)")
ANSIBLE_COMMAND = re.compile(r"""(?<![\w.-])ansible-playbook(?=[\s"'\\\]]|$)""")
ANSIBLE_HEADING = re.compile(r"(?:PLAY|TASK|RUNNING HANDLER) \[.+\] \*+|PLAY RECAP \*+")
QUOTED = re.compile(r"""(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')""")
SERVICE_TOKEN = re.compile(r"\b(?:tskey-|github_pat_|gh[pousr]_|glpat-)[A-Za-z0-9_.-]+")
COMMAND_RESULT = re.compile(r"(exit status \d+|signal: [\w-]+)\.\s*Output:\s?(.*)")
MASK = "[민감값 가림]"


def mask_ansible_fields(text: str) -> str:
    """따옴표로 경계가 확인되는 민감값은 그 뒤의 메시지와 결과 필드를 보존한다."""
    text = SERVICE_TOKEN.sub(MASK, text)
    parts = []
    start = 0
    while field := SENSITIVE_FIELD.search(text, start):
        parts.append(text[start:field.end()])
        if field.end() == len(text) and text.rstrip().endswith(","):
            return "".join(parts)  # 다음 줄에 이어지는 명령 인자는 리소스별로 가린다.
        value = QUOTED.match(text, field.end())
        if value:
            quote = text[field.end()]
            parts.append(quote + MASK + quote)
            start = value.end()
            continue
        # "cmd": "실행 명령 --token 값"과 같은 결과에서 다음 필드까지 가리지 않는다.
        parts.append(MASK)
        outer = next((item for item in QUOTED.finditer(text, start)
                      if item.start() < field.start() and field.end() < item.end()), None)
        if not outer:  # 공백이 섞이거나 잘린 값은 끝을 추측하지 않는다.
            return "".join(parts)
        parts.append(text[outer.end() - 1])
        start = outer.end()
    return "".join(parts) + text[start:]


class LocalExecConsole:
    """하나의 apply 또는 destroy에서만 Ansible 출력과 오류 재전송을 추적한다."""

    def __init__(self, console: DashboardConsole, forward: Callable[[str, str], None]):
        self.console = console
        self.forward = forward
        self.playbooks: set[str] = set()  # for_each로 동시에 실행된 대상은 서로 섞지 않는다.
        self.pending_argument: set[str] = set()  # 여러 줄로 출력된 명령 배열의 다음 값
        self.command_echo = False  # stderr에서 여러 줄로 나뉜 실행 명령을 읽는 동안만 켠다.
        self.ansible_error = False
        self.repeated_output = False  # 이미 stdout에 남긴 Ansible 결과인지 구분한다.
        self.error_address = ""
        self.status_prefix = ""

    def publish(self, stream: str, line: str) -> None:
        text = ANSI.sub("", line).rstrip("\r\n")
        if stream == "stderr":
            self.diagnostic(text)
        elif match := LOCAL_EXEC.fullmatch(text):
            self.provisioner_line(*match.groups())
        else:
            self.forward(stream, line)  # 기존 Terraform 진행 필터와 삭제 오류 처리를 유지한다.

    def provisioner_line(self, address: str, text: str) -> None:
        if text.startswith(("Executing:", "Suppressed by quiet=true")):  # 실행 명령에는 -e로 전달한 값이나 환경변수가 들어간다.
            self.playbooks.discard(address)
            self.pending_argument.discard(address)
            if ANSIBLE_COMMAND.search(text):
                self.playbooks.add(address)
            return
        if ANSIBLE_HEADING.fullmatch(text):  # quiet 모드나 스크립트를 거쳐 실행한 경우
            self.playbooks.add(address)
        if address not in self.playbooks:
            return
        if address in self.pending_argument and text.strip():
            self.pending_argument.discard(address)
            # Ansible은 명령 인자를 한 줄에 하나씩 들여써서 출력하기도 한다.
            indent = text[:len(text) - len(text.lstrip())]
            value = QUOTED.match(text, len(indent))
            text = indent + (f'"{MASK}"' + text[value.end():] if value else MASK)
        if text.rstrip().endswith(",") and any(m.end() == len(text) for m in SENSITIVE_FIELD.finditer(text)):
            self.pending_argument.add(address)
        safe = self.console.terminal_line(address, text, mask_fields=mask_ansible_fields)
        if safe:
            label = STRING_INDEX.sub("[*]", address)
            self.console.append("log", stream="stdout", text=f"{label} (local-exec): {safe}")

    def diagnostic(self, text: str) -> None:
        # Terraform은 실패한 명령을 줄바꿈해 쓴 뒤 이미 전송한 출력을 다시 붙인다.
        message = text.lstrip("│ ")
        if message.startswith(("Error:", "Warning:")) and not self.command_echo:
            self.repeated_output = False
            self.error_address = ""
        if self.repeated_output:
            return
        if message.startswith("Error running command "):
            self.command_echo = True
            self.ansible_error = self.error_address in self.playbooks
        if self.command_echo:
            self.ansible_error |= bool(ANSIBLE_COMMAND.search(message))
            # 긴 명령은 Terraform이 종료 코드와 Output: 사이에서도 줄을 바꾼다.
            combined = self.status_prefix + message
            self.status_prefix = ""
            if result := COMMAND_RESULT.search(combined):
                self.command_echo = False
                self.forward("stderr", f"local-exec: {result[1]}")
                self.repeated_output = self.ansible_error
                if not self.repeated_output and result[2]:  # 일반 셸 오류는 stdout에 공개하지 않았으므로 남긴다.
                    self.forward("stderr", result[2])
            elif partial := re.search(r"\b(?:exit(?: status(?: \d+\.?)?)?|signal: [\w-]+\.?)$", combined):
                self.status_prefix = partial[0] + " "
            return
        if message.startswith("with "):
            self.error_address = message[5:].removesuffix(",")
            text = STRING_INDEX.sub("[*]", text)
        self.forward("stderr", text)
