"""PostgreSQL JSON 로그 한 건을 Loki용 한 줄로 만든다. 원문, 바인드 값, 오류 상세는 전송하지 않는다."""
from datetime import datetime, timedelta, timezone
import re

from pglast import scan

SEOUL = timezone(timedelta(hours=9))
# JSON 로그의 parse/bind는 실행이 아니다. 실행 완료 한 건만 전송한다.
# CCE 감사 설정에서 실행 전에 문장을 남기면 완료 행에는 소요 시간만 남는다.
STATEMENT = re.compile(r"^(?P<duration>duration: [\d.]+ ms\s+)?(?:statement|execute [^:\r\n]*): (?P<sql>.+)$", re.S)
HIDDEN_SETTING = "[설정값이 포함된 SQL 생략]"
CONSTANTS = {"SCONST", "USCONST", "FCONST", "ICONST", "BCONST", "XCONST", "TRUE_P", "FALSE_P"}
COMMENTS = {"SQL_COMMENT", "C_COMMENT"}
TOO_LONG = "[긴 SQL 생략]"
UNREADABLE = "[SQL 분석 불가]"
MAX_MESSAGE = 3800  # journald가 긴 줄을 잘라 별개 이벤트로 보내지 않게 한다.


def safe_statement(sql):
    """문자열 안의 주석과 달러 인용도 PostgreSQL의 토큰 경계로 구별한다."""
    if len(sql) > 65536:
        return TOO_LONG
    try:
        parts = []
        end = 0
        command = None
        for token in scan(sql):
            gap = sql[end:token.start]
            if gap.strip():
                return UNREADABLE
            if gap and parts:
                parts.append(" ")
            value = sql[token.start:token.end + 1]
            end = token.end + 1
            # SET의 우변은 식별자여도 유효하다. DML의 UPDATE ... SET 열 이름은 유지한다.
            if token.name == "ASCII_59":
                command = None
            elif token.name not in COMMENTS:
                command = command or token.name
                if token.name == "SET" and command not in {"UPDATE", "INSERT", "WITH", "MERGE", "EXPLAIN"}:
                    return HIDDEN_SETTING
            if token.name in CONSTANTS:
                parts.append("?")
            elif token.name in COMMENTS:
                parts.append(" ")
            elif token.name == "PASSWORD":
                # 비밀번호 변경이나 사용자 생성 문장은 일부만 잘라 보여주지 않는다.
                return "[인증 정보가 포함된 SQL 생략]"
            elif token.name == "IDENT" and value.startswith('"'):
                parts.append(value)
            elif "'" in value or "$$" in value:
                return UNREADABLE
            else:
                parts.append(value)
        if sql[end:].strip():
            return UNREADABLE
        text = " ".join("".join(parts).split())
        if len(text.encode("utf-8")) > MAX_MESSAGE:
            return text.encode("utf-8")[:MAX_MESSAGE].decode("utf-8", "ignore") + " …"
        return text or None
    except Exception:
        # 구문 분석 오류 자체에 쿼리 조각이 들어갈 수 있다.
        return UNREADABLE


def event_time(value):
    # log_timezone을 바꾼 DB에서 수집 시각을 실행 시각으로 오인하지 않는다.
    if not isinstance(value, str):
        return None
    try:
        clock, zone = value.rsplit(" ", 1)
        offset = {"KST": SEOUL, "UTC": timezone.utc, "+09": SEOUL}.get(zone)
        if offset is None:
            return None
        return int(datetime.fromisoformat(clock).replace(tzinfo=offset).timestamp() * 1000)
    except ValueError:
        return None


def sql_event(record):
    if not isinstance(record, dict):
        return None
    level = record.get("error_severity")
    message = record.get("message")
    if not isinstance(message, str):
        return None
    failure = level in ("ERROR", "FATAL", "PANIC", "WARNING")
    if not failure and record.get("application_name") == "albatross_activity":
        return None
    # 오류의 message·detail은 애플리케이션이 자유롭게 넣을 수 있는 문구다.
    # 실제 실행문은 PostgreSQL의 구조화된 statement 필드에서만 가져온다.
    match = None
    if failure:
        statement = record.get("statement")
    else:
        if level not in ("LOG", None):
            return None
        match = STATEMENT.match(message)
        if not match or (not match["duration"] and level != "LOG"):
            return None
        statement = match["sql"]
    query = safe_statement(statement) if isinstance(statement, str) else None
    timestamp = event_time(record.get("timestamp")) or 0
    if failure:
        code = record.get("state_code")
        state = code if isinstance(code, str) and re.fullmatch("[0-9A-Z]{5}", code) else "-----"
        query = f"{level} {state}" + (f" · {query}" if query else "")
    elif query and match and not match["duration"]:
        query = f"실행 시작 · {query}"
    if query:
        return f"ALBPG_SQL {timestamp} {query}"
    return None
