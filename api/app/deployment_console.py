"""Mirror a local deployment command to a bounded, redacted console spool."""  # 실행 콘솔의 용도와 사용 조건을 설명한다

import argparse  # 실행 콘솔에 필요한 argparse 모듈을 불러온다
import hashlib  # 실행 콘솔에 필요한 hashlib 모듈을 불러온다
import json  # 실행 콘솔에 필요한 json 모듈을 불러온다
import os  # 실행 콘솔에 필요한 os 모듈을 불러온다
import re  # 실행 콘솔에 필요한 re 모듈을 불러온다
import sqlite3  # 실행 콘솔에 필요한 sqlite3 모듈을 불러온다
import subprocess  # 실행 콘솔에 필요한 subprocess 모듈을 불러온다
import sys  # 실행 콘솔에 필요한 sys 모듈을 불러온다
from collections.abc import Callable  # 출력 경로마다 민감값을 가리는 함수를 받는다.
from concurrent.futures import ThreadPoolExecutor  # concurrent.futures에서 ThreadPoolExecutor을 가져온다
from contextlib import closing  # contextlib에서 closing을 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다

TOOLS = {"terraform": "terraform", "ansible": "ansible-playbook", "aws": "aws"}  # 실행 콘솔의 TOOLS을 정한다
TAIL_SIZE = 200  # 실행 콘솔의 TAIL_SIZE를 정한다
MAX_EVENTS = 10_000  # 실행 콘솔의 최대 이벤트 목록을 정한다
MAX_CURSOR = 2**63 - 1  # 실행 콘솔의 MAX_CURSOR을 정한다
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")  # ANSI 검사에 쓸 정규식을 미리 컴파일한다
ANSIBLE_HEADING = re.compile(r"(PLAY|TASK) \[(.{1,140})\] \*+")  # ANSIBLE_HEADING 검사에 쓸 정규식을 미리 컴파일한다
ANSIBLE_LITERAL_NAME = re.compile(r"^[ \t]*-[ \t]+name:[ \t]+([\w][\w .()/+-]{0,139})[ \t]*$", re.MULTILINE)  # ANSIBLE_LITERAL_NAME 검사에 쓸 정규식을 미리 컴파일한다
TF_COUNTS = re.compile(r"(?:Plan: \d+ to add, \d+ to change, \d+ to destroy|"  # TF_COUNTS 검사에 쓸 정규식을 미리 컴파일한다
                       r"Apply complete! Resources: \d+ added, \d+ changed, \d+ destroyed)\.")  # Apply를 실행 콘솔 처리에 사용한다
TF_RESOURCE = re.compile(  # TF_RESOURCE 검사에 쓸 정규식을 미리 컴파일한다
    r"((?:module\.[\w-]+(?:\[(?:\d+|\*)\])?\.)*(?:data\.)?[\w-]+\.[\w-]+(?:\[(?:\d+|\*)\])?): "  # module를 실행 콘솔 처리에 사용한다
    r"((?:Creating|Modifying|Destroying|Reading|Still (?:creating|modifying|destroying|reading))"  # Creating을 실행 콘솔 처리에 사용한다
    r"\.\.\.(?: \[\d+[hms](?:\d+[hms])* elapsed\])?|"  # hms을 실행 콘솔 처리에 사용한다
    r"(?:Creation|Modifications|Destruction|Read) complete after \d+[hms](?:\d+[hms])*)(?: \[id=.*\])?"  # Creation을 실행 콘솔 처리에 사용한다
)  # 실행 콘솔의 인수 구성을 마친다
ANSIBLE_RESULT = re.compile(r"(ok|changed|skipping|fatal|failed): \[([\w.-]{1,96})\](?:.*)")  # Ansible 결과 검사에 쓸 정규식을 미리 컴파일한다
ANSIBLE_TOTALS = re.compile(r"([\w.-]{1,96})\s+: ((?:(?:ok|changed|unreachable|failed|skipped|rescued|ignored)=\d+\s*)+)")  # ANSIBLE_TOTALS 검사에 쓸 정규식을 미리 컴파일한다
SENSITIVE_FIELD = re.compile(  # 출력 형식에 따라 JSON, 셸 변수, 명령 옵션을 모두 확인한다.
    r"""\b[\w.-]*(?:password|passwd|secret|token|private[_-]?key|access[_-]?key|api[_-]?key|"""
    r"""auth[_-]?key|ansible_(?:ssh_|become_)?pass|authorization|credential|cookie)[\w.-]*"""
    r"""(?:\\*["'])?\s*[:=]\s*|"""
    r"""--(?:password|token|private-key|secret-key|api-key|auth-?key|extra-vars)(?:\s+|=|\\*["']\s*,\s*)""",
    re.IGNORECASE,
)
CREDENTIAL_IN_URL = re.compile(r"""(?<=://)[^/\s?#"\x27]+@""")  # 사용자 정보에 @가 있어도 호스트 앞까지 가린다.
AWS_ACCESS_KEY = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")  # AWS 접속 키 검사에 쓸 정규식을 미리 컴파일한다
BEARER = re.compile(r"(?i)\b(?:bearer|basic)\s+[a-zA-Z0-9._~+/=-]{8,}")  # BEARER 검사에 쓸 정규식을 미리 컴파일한다
PRIVATE_KEY_START = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")  # 사설 키 시작 검사에 쓸 정규식을 미리 컴파일한다
PRIVATE_KEY_END = re.compile(r"-----END [A-Z0-9 ]*PRIVATE KEY-----")  # 사설 키 종료 검사에 쓸 정규식을 미리 컴파일한다
TF_SOURCE_EXCERPT = re.compile(r"^\s*(?:│\s*)?\d+:\s")  # TF_SOURCE_EXCERPT 검사에 쓸 정규식을 미리 컴파일한다


def spool_path(directory: Path, stack_id: str) -> Path:  # 실행 콘솔의 spool_path 결과를 Path 형식으로 반환한다
    return directory / (hashlib.sha256(stack_id.encode()).hexdigest() + ".sqlite3")  # 실행 콘솔 처리 결과를 호출부에 반환한다


def console_directory() -> Path | None:  # 실행 콘솔의 console_directory 결과를 Path | None 형식으로 반환한다
    if location := os.getenv("MGMT_DEPLOY_CONSOLE_DIR"):  # location 조건에 따라 실행 콘솔 처리를 나눈다
        return Path(location).resolve()  # Path 호출 결과를 반환한다
    if runtime := os.getenv("MGMT_TERRAFORM_RUN_DIR"):  # 런타임 조건에 따라 실행 콘솔 처리를 나눈다
        return Path(runtime).resolve() / "deployment-console"  # Path 호출 결과를 반환한다
    if progress := os.getenv("MGMT_ANSIBLE_PROGRESS_DIR"):  # 진행률 조건에 따라 실행 콘솔 처리를 나눈다
        return Path(progress).resolve().with_name("deployment-console")  # Path 호출 결과를 반환한다
    return None  # 실행 콘솔 결과가 없음을 반환한다


def ansible_task_names(directory: Path) -> frozenset[str]:  # 실행 콘솔의 ansible_task_names 결과를 frozenset[str] 형식으로 반환한다
    files = [file for pattern in ("deploy*.yml", "prepare-hosts.yml", "backup-db.yml", "recover-db.yml", "restore-db.yml", "tasks/*.yml")  # 파일 목록 값을 결정할 조건을 비교한다
             for file in directory.glob(pattern)]  # 실행 콘솔에서 파일을 하나씩 처리한다
    if not files:  # 파일 목록 조건이 성립하지 않는 경우를 처리한다
        raise FileNotFoundError(directory)  # 실행 콘솔에서 FileNotFoundError을 호출부에 전달한다
    return frozenset({"Gathering Facts"}.union(*(ANSIBLE_LITERAL_NAME.findall(file.read_text(encoding="utf-8"))  # frozenset 호출 결과를 반환한다
                                                for file in files)))  # 실행 콘솔에서 파일을 하나씩 처리한다


def public_line(tool: str, line: str, task_names: frozenset[str] = frozenset()) -> str | None:  # 실행 콘솔의 public_line 결과를 str | None 형식으로 반환한다
    """Retain stable terminal progress fragments, excluding arbitrary payloads."""  # 실행 콘솔의 용도와 사용 조건을 설명한다
    line = ANSI.sub("", line).strip()  # sub 호출 결과를 한 줄 값으로 사용한다
    if len(line) > 512:  # 실행 콘솔에서 항목 수가 허용 범위에 있는지 확인한다
        return None  # 실행 콘솔 결과가 없음을 반환한다
    if tool == "terraform":  # tool 값이 비교 기준과 일치하는지 확인한다
        if TF_COUNTS.fullmatch(line):  # TF_COUNTS.fullmatch 조건에 따라 실행 콘솔 처리를 나눈다
            return line  # 한 줄을 호출부에 반환한다
        # Terraform addresses may include string keys. Keep the address without the key value.
        line = re.sub(r'\["(?:[^"\\]|\\.)*"\]', "[*]", line, count=8)  # sub 호출 결과를 한 줄 값으로 사용한다
        if match := TF_RESOURCE.fullmatch(line):  # 일치 결과 조건에 따라 실행 콘솔 처리를 나눈다
            return f"{match[1]}: {match[2]}"  # 실행 콘솔 처리 결과를 호출부에 반환한다
        if line in {"Initializing the backend...", "Initializing provider plugins..."}:  # 한 줄 조건에 따라 실행 콘솔 처리를 나눈다
            return line  # 한 줄을 호출부에 반환한다
        if line.lstrip("│ ").startswith("Error:"):  # line.lstrip 조건에 따라 실행 콘솔 처리를 나눈다
            return "Error: see the original Terraform console for details."  # 실행 콘솔 처리 결과를 호출부에 반환한다
    if tool == "ansible":  # tool 값이 비교 기준과 일치하는지 확인한다
        if heading := ANSIBLE_HEADING.fullmatch(line):  # heading 조건에 따라 실행 콘솔 처리를 나눈다
            name = heading[2] if heading[2] in task_names else "started"  # 이름 값을 결정할 조건을 비교한다
            return f"{heading[1]} [{name}] " + "*" * max(5, 78 - len(name) - len(heading[1]))  # 실행 콘솔 처리 결과를 호출부에 반환한다
        if line.startswith("PLAY RECAP ") and line.endswith("*"):  # line.startswith 조건에 따라 실행 콘솔 처리를 나눈다
            return "PLAY RECAP ****************************************************************"  # 실행 콘솔 처리 결과를 호출부에 반환한다
        if match := ANSIBLE_RESULT.fullmatch(line):  # 일치 결과 조건에 따라 실행 콘솔 처리를 나눈다
            return f"{match[1]}: [{match[2]}]"  # 실행 콘솔 처리 결과를 호출부에 반환한다
        if match := ANSIBLE_TOTALS.fullmatch(line):  # 일치 결과 조건에 따라 실행 콘솔 처리를 나눈다
            return f"{match[1]} : {match[2]}"  # 실행 콘솔 처리 결과를 호출부에 반환한다
    if tool == "aws" and line.startswith(("An error occurred (", "aws: error:")):  # tool 값이 비교 기준과 일치하는지 확인한다
        return "aws: error: see the original AWS CLI console for details."  # 실행 콘솔 처리 결과를 호출부에 반환한다
    return None  # 실행 콘솔 결과가 없음을 반환한다


class ConsoleSpool:  # 실행 콘솔 관련 데이터와 동작을 ConsoleSpool 클래스에 모은다
    def __init__(self, path: Path):  # 실행 콘솔 객체의 초기 상태와 사용할 자원을 설정한다
        self.path = path  # 실행 콘솔의 경로를 정한다

    def initialize(self):  # 실행 콘솔에서 initialize 작업을 처리한다
        self.path.parent.mkdir(parents=True, exist_ok=True)  # 실행 콘솔에서 mkdir을 호출한다
        with closing(sqlite3.connect(self.path)) as connection, connection:  # 실행 콘솔 처리 후 자원을 정리할 수 있게 범위를 정한다
            # 본문 1행 · 연결을 실행 콘솔 본문에 포함한다
            # 본문 2행 · console_events 테이블이 없으면 만든다
            # 본문 3행 · ID, 유형, 전송 데이터를 저장할 열을 정의한다
            # 본문 4행 · 실행 콘솔 쿼리에 열이나 매개변수를 연결한다
            connection.execute("""
                CREATE TABLE IF NOT EXISTS console_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, payload TEXT NOT NULL
                )
            """)  # 실행 콘솔 쿼리에 열이나 매개변수를 연결한다

    def append(self, kind: str, **payload):  # 유형을 받아 실행 콘솔의 append 작업을 처리한다
        payload["at"] = datetime.now(UTC).isoformat()  # 전송 데이터에 키별 값을 기록한다
        with closing(sqlite3.connect(self.path)) as connection, connection:  # 실행 콘솔 처리 후 자원을 정리할 수 있게 범위를 정한다
            event = connection.execute("INSERT INTO console_events (kind, payload) VALUES (?, ?)",  # console_events 기록을 추가한다
                                       (kind, json.dumps(payload, ensure_ascii=False)))  # 유형을 append 처리에 사용한다
            connection.execute("DELETE FROM console_events WHERE id <= ?", (event.lastrowid - MAX_EVENTS,))  # console_events 삭제할 행을 지정한다

    def read(self, after: int | None) -> tuple[bool, list[tuple[int, str, str]]]:  # 실행 콘솔의 read 결과를 tuple[bool, list[tuple[int, str, 형식으로 반환한다
        if not self.path.is_file():  # self.path.is_file 조건이 성립하지 않는 경우를 처리한다
            return False, []  # 실행 콘솔 처리 결과를 호출부에 반환한다
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=1)) as connection:  # 실행 콘솔 처리 후 자원을 정리할 수 있게 범위를 정한다
            connection.execute("BEGIN")  # 실행 콘솔의 SQL과 인수를 DB에 전달한다
            first, last = connection.execute("SELECT min(id), max(id) FROM console_events").fetchone()  # 첫, 마지막을 결과에서 나누어 받는다
            reset = after is not None and first is not None and (after < first - 1 or after > last)  # reset 값을 결정할 조건을 비교한다
            if after is None or reset:  # 변경 후 값이 있는지 확인한다
                rows = connection.execute("SELECT * FROM console_events ORDER BY id DESC LIMIT ?", (TAIL_SIZE,)).fetchall()  # 실행 콘솔 조회 결과에 포함할 열을 선택한다
                return reset, list(reversed(rows))  # 실행 콘솔 처리 결과를 호출부에 반환한다
            rows = connection.execute("SELECT * FROM console_events WHERE id > ? ORDER BY id LIMIT ?",  # 실행 콘솔 조회 결과에 포함할 열을 선택한다
                                      (after, TAIL_SIZE)).fetchall()  # 변경 후를 read 처리에 사용한다
            return False, rows  # 실행 콘솔 처리 결과를 호출부에 반환한다


def relay_command(command, publish, *, output=None, timeout=None, wait=None, **options) -> int:  # 실행 콘솔의 relay_command 결과를 int 형식으로 반환한다
    """Drain both pipes concurrently so progress reaches the spool while the child runs."""  # 실행 콘솔의 용도와 사용 조건을 설명한다
    def copy_stream(source, name):  # 원본, 이름을 받아 실행 콘솔의 copy_stream 작업을 처리한다
        continued = False  # continued를 거짓으로 설정한다
        with source:  # 실행 콘솔 처리 후 자원을 정리할 수 있게 범위를 정한다
            for raw in iter(lambda: source.readline(8192), b""):  # 실행 콘솔에서 원본 값을 하나씩 처리한다
                if output is not None:  # 출력 값이 있는지 확인한다
                    output[name].write(raw)  # 출력을 copy_stream 처리에 사용한다
                    output[name].flush()  # 출력을 copy_stream 처리에 사용한다
                complete = raw.endswith(b"\n") or len(raw) < 8192  # complete 값을 결정할 조건을 비교한다
                if publish is not None and complete and not continued:  # publish 값이 있는지 확인한다
                    publish(name, raw.decode(errors="replace"))  # 실행 콘솔에서 publish을 호출한다
                continued = not complete  # 실행 콘솔의 continued를 정한다

    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options) as process:  # 실행 콘솔 처리 후 자원을 정리할 수 있게 범위를 정한다
        with ThreadPoolExecutor(max_workers=2) as workers:  # 실행 콘솔 처리 후 자원을 정리할 수 있게 범위를 정한다
            stdout = workers.submit(copy_stream, process.stdout, "stdout")  # submit 호출 결과를 stdout 값으로 사용한다
            stderr = workers.submit(copy_stream, process.stderr, "stderr")  # submit 호출 결과를 stderr 값으로 사용한다
            try:  # 실행 콘솔 작업 중 발생할 예외를 이 범위에서 처리한다
                code = process.wait(timeout=timeout) if wait is None else wait(process)  # 코드 값을 결정할 조건을 비교한다
            except BaseException:  # 실행 콘솔에서 BaseException을 받아 처리한다
                if process.poll() is None:  # process.poll 값이 있는지 확인한다
                    process.kill()  # 실행 콘솔에서 kill을 호출한다
                process.wait()  # 실행 콘솔에서 wait을 호출한다
                raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
            stdout.result()  # 실행 콘솔에서 result을 호출한다
            stderr.result()  # 실행 콘솔에서 result을 호출한다
    return 128 - code if code < 0 else code  # 실행 콘솔 처리 결과를 호출부에 반환한다


class DashboardConsole:  # 실행 콘솔 관련 데이터와 동작을 DashboardConsole 클래스에 모은다
    def __init__(self, spool: ConsoleSpool, run_id: str, tool: str = "terraform"):  # 실행 콘솔 객체의 초기 상태와 사용할 자원을 설정한다
        self.spool = spool  # 실행 콘솔의 spool을 정한다
        self.run_id = run_id  # 실행 콘솔의 실행 ID를 정한다
        self.tool = tool  # 실행 콘솔의 tool을 정한다
        self.unavailable = False  # unavailable를 거짓으로 설정한다
        self.private_key_streams = set()  # private_key_streams 항목을 모을 빈 공간을 준비한다

    def append(self, kind: str, **payload):  # 유형을 받아 실행 콘솔의 append 작업을 처리한다
        if self.unavailable:  # self.unavailable 조건에 따라 실행 콘솔 처리를 나눈다
            return  # 실행 콘솔 처리를 여기서 끝낸다
        try:  # 실행 콘솔 작업 중 발생할 예외를 이 범위에서 처리한다
            self.spool.append(kind, run_id=self.run_id, tool=self.tool, **payload)  # self.spool에 항목을 추가한다
        except (OSError, sqlite3.Error):  # 실행 콘솔에서 OSError, Error을 받아 처리한다
            self.unavailable = True  # unavailable를 참으로 설정한다
            print("Could not write the dashboard console spool.", file=sys.stderr)  # 실행 콘솔에서 print을 호출한다

    def terminal_line(self, stream: str, line: str, *,
                      mask_fields: Callable[[str], str] | None = None) -> str | None:
        """출력별 개인키 본문을 건너뛰고 콘솔에 보낼 한 줄을 정리한다."""
        text = ANSI.sub("", line).rstrip("\r\n")  # sub 호출 결과를 문자열 값으로 사용한다
        if stream in self.private_key_streams:  # 스트림 조건에 따라 실행 콘솔 처리를 나눈다
            if PRIVATE_KEY_END.search(text):  # PRIVATE_KEY_END.search 조건에 따라 실행 콘솔 처리를 나눈다
                self.private_key_streams.discard(stream)  # self.private_key_streams을 목록에서 뺀다
            return None  # 실행 콘솔 결과가 없음을 반환한다
        if PRIVATE_KEY_START.search(text):  # PRIVATE_KEY_START.search 조건에 따라 실행 콘솔 처리를 나눈다
            if not PRIVATE_KEY_END.search(text):  # PRIVATE_KEY_END.search 조건이 성립하지 않는 경우를 처리한다
                self.private_key_streams.add(stream)  # self.private_key_streams에 항목을 추가한다
            return "[민감값 가림]"  # 실행 콘솔 처리 결과를 호출부에 반환한다
        if self.tool == "terraform" and stream == "stderr" and TF_SOURCE_EXCERPT.match(text):  # self.tool 값이 비교 기준과 일치하는지 확인한다
            # A diagnostic can quote local tfvars verbatim. Keep its filename and message.
            return None  # 실행 콘솔 결과가 없음을 반환한다
        if mask_fields is not None:  # local-exec는 같은 줄의 공개 가능한 JSON 결과도 남긴다.
            text = mask_fields(text)
        elif secret := SENSITIVE_FIELD.search(text):  # 비밀 값 조건에 따라 실행 콘솔 처리를 나눈다
            text = text[:secret.end()] + "[민감값 가림]"  # 실행 콘솔의 문자열을 정한다
        text = CREDENTIAL_IN_URL.sub("[민감값 가림]@", text)  # sub 호출 결과를 문자열 값으로 사용한다
        text = AWS_ACCESS_KEY.sub("[민감값 가림]", text)  # sub 호출 결과를 문자열 값으로 사용한다
        return BEARER.sub("[민감값 가림]", text)  # sub 호출 결과를 반환한다

    def publish(self, stream: str, line: str):  # 스트림, 한 줄을 받아 실행 콘솔의 publish 작업을 처리한다
        if self.tool == "terraform" and stream == "stdout":  # self.tool 값이 비교 기준과 일치하는지 확인한다
            text = public_line(self.tool, line)  # public_line 호출 결과를 문자열 값으로 사용한다
        else:  # 실행 콘솔에서 앞 조건에 해당하지 않는 경우를 처리한다
            text = self.terminal_line(stream, line)  # terminal_line 호출 결과를 문자열 값으로 사용한다
        if text:  # 문자열 조건에 따라 실행 콘솔 처리를 나눈다
            self.append("log", stream=stream, text=text)  # self에 항목을 추가한다


def dashboard_console(stack_id: str, run_id: str) -> DashboardConsole | None:  # 실행 콘솔의 dashboard_console 결과를 DashboardConsole | None 형식으로 반환한다
    if (directory := console_directory()) is None:  # 디렉터리 값이 있는지 확인한다
        return None  # 실행 콘솔 결과가 없음을 반환한다
    try:  # 실행 콘솔 작업 중 발생할 예외를 이 범위에서 처리한다
        spool = ConsoleSpool(spool_path(directory, stack_id))  # ConsoleSpool 호출 결과를 spool 값으로 사용한다
        spool.initialize()  # 실행 콘솔에서 initialize를 호출한다
    except (OSError, sqlite3.Error):  # 실행 콘솔에서 OSError, Error을 받아 처리한다
        print("Could not initialize the dashboard console spool.", file=sys.stderr)  # 실행 콘솔에서 print을 호출한다
        return None  # 실행 콘솔 결과가 없음을 반환한다
    return DashboardConsole(spool, run_id)  # DashboardConsole 호출 결과를 반환한다


def record(spool: ConsoleSpool, run_id: str, tool: str, args: list[str],  # spool, 실행 ID를 받아 실행 콘솔의 record 작업을 처리한다
           task_names: frozenset[str] = frozenset()) -> int:  # 작업 이름 목록 값을 결정할 조건을 비교한다
    spool.initialize()  # 실행 콘솔에서 initialize를 호출한다
    context = {"run_id": run_id, "tool": tool}  # 실행 콘솔의 문맥을 정한다
    spool.append("run", **context, status="running", exit_code=None)  # spool에 항목을 추가한다
    env = os.environ.copy()  # 환경변수를 실행 환경에서 읽는다
    if tool == "ansible":  # tool 값이 비교 기준과 일치하는지 확인한다
        env["PYTHONUNBUFFERED"] = "1"  # 환경변수에 키별 값을 기록한다
    warned = False  # warned를 거짓으로 설정한다

    def publish(name, line):  # 이름, 한 줄을 받아 실행 콘솔의 publish 작업을 처리한다
        nonlocal warned  # nonlocal을 publish 처리에 사용한다
        if text := public_line(tool, line, task_names):  # 문자열 조건에 따라 실행 콘솔 처리를 나눈다
            try:  # 실행 콘솔 작업 중 발생할 예외를 이 범위에서 처리한다
                spool.append("log", **context, stream=name, text=text)  # spool에 항목을 추가한다
            except (OSError, sqlite3.Error):  # 실행 콘솔에서 OSError, Error을 받아 처리한다
                if not warned:  # warned 조건이 성립하지 않는 경우를 처리한다
                    print("Console spool is unavailable; command output continues locally.", file=sys.stderr)  # 실행 콘솔에서 print을 호출한다
                    warned = True  # warned를 참으로 설정한다

    try:  # 실행 콘솔 작업 중 발생할 예외를 이 범위에서 처리한다
        code = relay_command([TOOLS[tool], *args], publish, env=env,  # relay_command 호출 결과를 코드 값으로 사용한다
                             output={"stdout": sys.stdout.buffer, "stderr": sys.stderr.buffer})  # 실행 콘솔의 출력을 정한다
    except OSError:  # 실행 콘솔에서 OSError을 받아 처리한다
        spool.append("run", **context, status="failed", exit_code=127)  # spool에 항목을 추가한다
        raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
    try:  # 실행 콘솔 작업 중 발생할 예외를 이 범위에서 처리한다
        spool.append("run", **context, status="succeeded" if code == 0 else "failed", exit_code=code)  # spool에 항목을 추가한다
    except sqlite3.Error:  # 실행 콘솔에서 Error을 받아 처리한다
        print("Could not record the command exit status in the console spool.", file=sys.stderr)  # 실행 콘솔에서 print을 호출한다
    return code  # 코드를 호출부에 반환한다


def main():  # 실행 콘솔에서 명령행 인수를 받아 요청한 작업을 실행한다
    from uuid import uuid4  # uuid에서 uuid4를 가져온다

    parser = argparse.ArgumentParser(description=__doc__)  # ArgumentParser 호출 결과를 parser 값으로 사용한다
    parser.add_argument("--directory", type=Path, default=os.getenv("MGMT_DEPLOY_CONSOLE_DIR"))  # 실행 콘솔에서 add_argument을 호출한다
    parser.add_argument("--stack-id", required=True)  # 실행 콘솔에서 add_argument을 호출한다
    parser.add_argument("--tool", choices=TOOLS, required=True)  # 실행 콘솔에서 add_argument을 호출한다
    parser.add_argument("--ansible-playbooks-dir", type=Path, help="Approved checkout for displaying literal task names")  # 실행 콘솔에서 add_argument을 호출한다
    parser.add_argument("args", nargs=argparse.REMAINDER)  # 실행 콘솔에서 add_argument을 호출한다
    options = parser.parse_args()  # parse_args 호출 결과를 옵션 값으로 사용한다
    args = options.args[1:] if options.args[:1] == ["--"] else options.args  # 인수 값을 결정할 조건을 비교한다
    if options.directory is None or not args:  # options.directory 값이 있는지 확인한다
        parser.error("Specify --directory and the existing command arguments after --.")  # 실행 콘솔에서 error을 호출한다
    try:  # 실행 콘솔 작업 중 발생할 예외를 이 범위에서 처리한다
        names = ansible_task_names(options.ansible_playbooks_dir) if options.ansible_playbooks_dir else frozenset()  # 조건에 맞춰 이름 목록을 선택한다
        spool = ConsoleSpool(spool_path(options.directory.resolve(), options.stack_id))  # ConsoleSpool 호출 결과를 spool 값으로 사용한다
        return record(spool, str(uuid4()), options.tool, args, names)  # record 호출 결과를 반환한다
    except (OSError, sqlite3.Error) as exc:  # 실행 콘솔에서 OSError, Error을 받아 처리한다
        parser.exit(1, f"Could not start the local console recorder ({type(exc).__name__}).\n")  # 실행 콘솔에서 exit을 호출한다


if __name__ == "__main__":  # 이름 값이 비교 기준과 일치하는지 확인한다
    sys.exit(main())  # 실행 콘솔에서 exit을 호출한다
