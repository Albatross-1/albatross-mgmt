import argparse  # 시연 데이터에 필요한 argparse 모듈을 불러온다
import logging  # 시연 데이터에 필요한 logging 모듈을 불러온다
import os  # 시연 데이터에 필요한 os 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Any, Literal  # typing에서 Any, Literal을 가져온다

import psycopg  # 시연 데이터에 필요한 psycopg 모듈을 불러온다

from .database_settings import database_dsn  # database_settings에서 database_dsn을 가져온다

logger = logging.getLogger(__name__)  # 모듈 이름으로 시연 데이터 로그를 구분한다


class DemoDataUnavailable(Exception):  # 시연 데이터 관련 데이터와 동작을 DemoDataUnavailable 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


def read_demo_data(  # 시연 데이터에서 모의 장애 데이터를 읽는다
    fixture_key: Literal["environment", "metrics"], *, node_id: str | None = None,  # fixture_key 값이 아직 없음을 나타낸다
) -> dict[str, Any] | None:  # read_demo_data 호출부에서 받을 반환 형식을 지정한다
    try:  # 시연 데이터 작업 중 발생할 예외를 이 범위에서 처리한다
        with psycopg.connect(database_dsn(), connect_timeout=4) as connection:  # 시연 데이터 처리 후 자원을 정리할 수 있게 범위를 정한다
            if node_id is None:  # 노드 ID 값이 있는지 확인한다
                row = connection.execute(  # 시연 데이터의 SQL과 인수를 DB에 전달한다
                    "SELECT payload FROM albatross_demo.fixture_document WHERE fixture_key = %s",  # 시연 데이터 조회 결과에 포함할 열을 선택한다
                    (fixture_key,),  # fixture_key를 read_demo_data 처리에 사용한다
                ).fetchone()  # fetchone를 read_demo_data 처리에 사용한다
            else:  # 시연 데이터에서 앞 조건에 해당하지 않는 경우를 처리한다
                row = connection.execute(  # 시연 데이터의 SQL과 인수를 DB에 전달한다
                    "SELECT payload -> %s::text FROM albatross_demo.fixture_document WHERE fixture_key = %s",  # 시연 데이터 조회 결과에 포함할 열을 선택한다
                    (node_id, fixture_key),  # 노드 ID를 read_demo_data 처리에 사용한다
                ).fetchone()  # fetchone를 read_demo_data 처리에 사용한다
    except (psycopg.Error, ValueError) as exc:  # 시연 데이터에서 Error, ValueError을 받아 처리한다
        logger.warning("Demo database read failed with %s", type(exc).__name__)  # 시연 데이터 처리 중 확인한 내용을 로그에 남긴다
        raise DemoDataUnavailable from None  # 시연 데이터의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다

    if row is None:  # 행 값이 있는지 확인한다
        raise DemoDataUnavailable  # 시연 데이터에서 DemoDataUnavailable를 호출부에 전달한다
    if row[0] is None and node_id is not None:  # 행 값이 있는지 확인한다
        return None  # 시연 데이터 결과가 없음을 반환한다
    if not isinstance(row[0], dict):  # 시연 데이터에서 예상한 자료형과 다른지 확인한다
        raise DemoDataUnavailable  # 시연 데이터에서 DemoDataUnavailable를 호출부에 전달한다
    return row[0]  # 시연 데이터 처리 결과를 호출부에 반환한다


def seed_demo_data(directory: Path) -> None:  # 디렉터리를 받아 시연 데이터의 seed_demo_data 작업을 처리한다
    scripts = [  # 시연 데이터의 스크립트 목록을 정한다
        (directory / filename).read_text(encoding="utf-8")  # 디렉터리를 seed_demo_data 처리에 사용한다
        for filename in ("01_incident_schema.sql", "10_demo_schema.sql", "11_demo_seed.sql", "13_demo_incidents.sql", "14_demo_web16.sql")  # 시연 데이터에서 filename를 하나씩 처리한다
    ]  # seed_demo_data의 값 구성을 마친다
    # The scripts own their transactions. Hold the lock across the entire seed.
    with psycopg.connect(database_dsn(), connect_timeout=4, autocommit=True) as connection:  # 시연 데이터 처리 후 자원을 정리할 수 있게 범위를 정한다
        connection.execute("SELECT pg_advisory_lock(42, 2)")  # 시연 데이터 조회 결과에 포함할 열을 선택한다
        for script in scripts:  # 시연 데이터에서 스크립트를 하나씩 처리한다
            connection.execute(script)  # 시연 데이터의 SQL과 인수를 DB에 전달한다
        keys = connection.execute("SELECT fixture_key FROM albatross_demo.fixture_document").fetchall()  # 시연 데이터 조회 결과에 포함할 열을 선택한다
        if {key for (key,) in keys} != {"environment", "metrics"}:  # 시연 데이터 값이 비교 기준과 일치하는지 확인한다
            raise DemoDataUnavailable  # 시연 데이터에서 DemoDataUnavailable를 호출부에 전달한다


def main():  # 시연 데이터에서 명령행 인수를 받아 요청한 작업을 실행한다
    parser = argparse.ArgumentParser(description="Initialize the management demo database")  # ArgumentParser 호출 결과를 parser 값으로 사용한다
    parser.add_argument("sql_directory", type=Path)  # 시연 데이터에서 add_argument을 호출한다
    args = parser.parse_args()  # parse_args 호출 결과를 인수 값으로 사용한다
    if os.getenv("MGMT_ENV") != "dev":  # os.getenv 값이 비교 기준과 일치하는지 확인한다
        raise SystemExit("데모 시드를 적용하려면 MGMT_ENV=dev로 설정하세요.")  # 시연 데이터에서 SystemExit을 호출부에 전달한다
    try:  # 시연 데이터 작업 중 발생할 예외를 이 범위에서 처리한다
        seed_demo_data(args.sql_directory)  # 시연 데이터에서 seed_demo_data를 호출한다
    except OSError as exc:  # 시연 데이터에서 OSError을 받아 처리한다
        raise SystemExit(f"mgmt-db SQL 파일을 읽을 수 없습니다. 마운트 경로를 확인하세요. ({exc.filename})") from None  # 시연 데이터의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except (psycopg.Error, ValueError, DemoDataUnavailable) as exc:  # 시연 데이터에서 Error, ValueError, DemoDataUnavailable를 받아 처리한다
        raise SystemExit(  # 시연 데이터에서 SystemExit을 호출부에 전달한다
            f"데모 DB 초기화에 실패했습니다. PostgreSQL 설정과 mgmt-db SQL을 확인하세요. ({type(exc).__name__})"  # ‘데모’ 문구를 시연 데이터에 포함한다
        ) from None  # from을 main 처리에 사용한다
    print("데모 DB 시드가 준비됐습니다.")  # 시연 데이터에서 print을 호출한다


if __name__ == "__main__":  # 이름 값이 비교 기준과 일치하는지 확인한다
    main()  # 시연 데이터에서 main을 호출한다
