import argparse
import logging
import os
from pathlib import Path
from typing import Any, Literal

import psycopg

from .database_settings import database_dsn

logger = logging.getLogger(__name__)


class DemoDataUnavailable(Exception):
    pass


def read_demo_data(
    fixture_key: Literal["environment", "metrics"], *, node_id: str | None = None,
) -> dict[str, Any] | None:
    try:
        with psycopg.connect(database_dsn(), connect_timeout=4) as connection:
            if node_id is None:
                row = connection.execute(
                    "SELECT payload FROM albatross_demo.fixture_document WHERE fixture_key = %s",
                    (fixture_key,),
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT payload -> %s::text FROM albatross_demo.fixture_document WHERE fixture_key = %s",
                    (node_id, fixture_key),
                ).fetchone()
    except (psycopg.Error, ValueError) as exc:
        logger.warning("Demo database read failed with %s", type(exc).__name__)
        raise DemoDataUnavailable from None

    if row is None:
        raise DemoDataUnavailable
    if row[0] is None and node_id is not None:
        return None
    if not isinstance(row[0], dict):
        raise DemoDataUnavailable
    return row[0]


def seed_demo_data(directory: Path) -> None:
    scripts = [
        (directory / filename).read_text(encoding="utf-8")
        for filename in ("01_incident_schema.sql", "10_demo_schema.sql", "11_demo_seed.sql", "13_demo_incidents.sql", "14_demo_web16.sql")
    ]
    # The scripts own their transactions. Hold the lock across the entire seed.
    with psycopg.connect(database_dsn(), connect_timeout=4, autocommit=True) as connection:
        connection.execute("SELECT pg_advisory_lock(42, 2)")
        for script in scripts:
            connection.execute(script)
        keys = connection.execute("SELECT fixture_key FROM albatross_demo.fixture_document").fetchall()
        if {key for (key,) in keys} != {"environment", "metrics"}:
            raise DemoDataUnavailable


def main():
    parser = argparse.ArgumentParser(description="Initialize the management demo database")
    parser.add_argument("sql_directory", type=Path)
    args = parser.parse_args()
    if os.getenv("MGMT_ENV") != "dev":
        raise SystemExit("데모 시드를 적용하려면 MGMT_ENV=dev로 설정하세요.")
    try:
        seed_demo_data(args.sql_directory)
    except OSError as exc:
        raise SystemExit(f"mgmt-db SQL 파일을 읽을 수 없습니다. 마운트 경로를 확인하세요. ({exc.filename})") from None
    except (psycopg.Error, ValueError, DemoDataUnavailable) as exc:
        raise SystemExit(
            f"데모 DB 초기화에 실패했습니다. PostgreSQL 설정과 mgmt-db SQL을 확인하세요. ({type(exc).__name__})"
        ) from None
    print("데모 DB 시드가 준비됐습니다.")


if __name__ == "__main__":
    main()
