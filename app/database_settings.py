import os
from pathlib import Path

from psycopg.conninfo import make_conninfo


def database_dsn() -> str:
    existing = os.getenv("MGMT_DB_DSN")
    if existing:
        return existing

    host = os.getenv("MGMT_DB_HOST")
    name = os.getenv("MGMT_DB_NAME")
    user = os.getenv("MGMT_DB_USER")
    password_file = os.getenv("MGMT_DB_PASSWORD_FILE")
    if not all((host, name, user, password_file)):
        raise ValueError("관리 PostgreSQL 연결 설정을 확인하세요.")
    try:
        password = Path(password_file).read_text(encoding="utf-8").rstrip("\r\n")
    except (OSError, UnicodeError):
        raise ValueError("관리 PostgreSQL 암호 파일을 읽을 수 없습니다.") from None
    if not password:
        raise ValueError("관리 PostgreSQL 암호 파일이 비어 있습니다.")
    return make_conninfo(host=host, dbname=name, user=user, password=password)
