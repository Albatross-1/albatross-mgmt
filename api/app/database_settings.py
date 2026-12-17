import os  # 관리 DB 접속에 필요한 os 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다

from psycopg.conninfo import make_conninfo  # psycopg.conninfo에서 make_conninfo를 가져온다


def database_dsn() -> str:  # 관리 DB 접속의 database_dsn 결과를 str 형식으로 반환한다
    existing = os.getenv("MGMT_DB_DSN")  # existing을 MGMT_DB_DSN에서 읽는다
    if existing:  # existing 조건에 따라 관리 DB 접속 처리를 나눈다
        return existing  # existing을 호출부에 반환한다

    host = os.getenv("MGMT_DB_HOST")  # 호스트를 MGMT_DB_HOST에서 읽는다
    name = os.getenv("MGMT_DB_NAME")  # 이름을 MGMT_DB_NAME에서 읽는다
    user = os.getenv("MGMT_DB_USER")  # 사용자를 MGMT_DB_USER에서 읽는다
    password_file = os.getenv("MGMT_DB_PASSWORD_FILE")  # 비밀번호 파일을 MGMT_DB_PASSWORD_FILE에서 읽는다
    if not all((host, name, user, password_file)):  # 관리 DB 접속에서 조건을 어긴 항목이 있는지 확인한다
        raise ValueError("관리 PostgreSQL 연결 설정을 확인하세요.")  # 관리 DB 접속에서 ValueError을 호출부에 전달한다
    try:  # 관리 DB 접속 작업 중 발생할 예외를 이 범위에서 처리한다
        password = Path(password_file).read_text(encoding="utf-8").rstrip("\r\n")  # Path 호출 결과를 비밀번호 값으로 사용한다
    except (OSError, UnicodeError):  # 관리 DB 접속에서 OSError, UnicodeError을 받아 처리한다
        raise ValueError("관리 PostgreSQL 암호 파일을 읽을 수 없습니다.") from None  # 관리 DB 접속의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    if not password:  # 비밀번호 조건이 성립하지 않는 경우를 처리한다
        raise ValueError("관리 PostgreSQL 암호 파일이 비어 있습니다.")  # 관리 DB 접속에서 ValueError을 호출부에 전달한다
    return make_conninfo(host=host, dbname=name, user=user, password=password)  # make_conninfo 호출 결과를 반환한다
