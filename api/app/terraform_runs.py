"""실행 이력 모델과 저장소의 기존 가져오기 경로를 유지한다."""  # Terraform 실행 기록 모듈의 책임을 문서화한다


import argparse  # Terraform 실행 기록에 필요한 argparse 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다

import psycopg  # Terraform 실행 기록에 필요한 psycopg 모듈을 불러온다
from fastapi import HTTPException  # fastapi에서 HTTPException을 가져온다

from .database_settings import database_dsn  # database_settings에서 database_dsn을 가져온다
from .stacks import selected_stack  # stacks에서 selected_stack을 가져온다

from .terraform.repository import (  # terraform.repository 모듈에서 Terraform 실행 기록에 필요한 이름을 가져온다
    RunStatus,  # 실행 상태를 관련 항목에 포함한다
    Identifier,  # 식별자를 관련 항목에 포함한다
    EvidenceCode,  # 판정 근거 코드를 관련 항목에 포함한다
    ACTIVE,  # 활성을 관련 항목에 포함한다
    TerraformEvent,  # Terraform 이벤트를 관련 항목에 포함한다
    TerraformRun,  # Terraform 실행을 관련 항목에 포함한다
    TerraformRunDetail,  # Terraform 실행 상세 정보를 관련 항목에 포함한다
    TerraformRuns,  # Terraform 실행 목록을 관련 항목에 포함한다
    TerraformRunStore,  # Terraform 실행 저장소를 관련 항목에 포함한다
)  # Terraform 실행 기록의 인수 구성을 마친다


def main():  # Terraform 실행 기록에서 명령행 인수를 받아 요청한 작업을 실행한다
    parser = argparse.ArgumentParser(description="Set up or import Terraform observations into the management database")  # parser 값을 결정할 조건을 비교한다
    commands = parser.add_subparsers(dest="command", required=True)  # add_subparsers 호출 결과를 명령 목록 값으로 사용한다
    commands.add_parser("init", help="Apply the Terraform history schema")  # Terraform 실행 기록에서 add_parser을 호출한다
    record = commands.add_parser("record", help="Import a trusted, normalized Terraform run snapshot")  # add_parser 호출 결과를 기록 값으로 사용한다
    record.add_argument("snapshot", type=Path)  # Terraform 실행 기록에서 add_argument을 호출한다
    args = parser.parse_args()  # parse_args 호출 결과를 인수 값으로 사용한다
    try:  # Terraform 실행 기록 작업 중 발생할 예외를 이 범위에서 처리한다
        store = TerraformRunStore(database_dsn())  # TerraformRunStore 호출 결과를 저장소 값으로 사용한다
        if args.command == "init":  # args.command 값이 비교 기준과 일치하는지 확인한다
            store.initialize()  # Terraform 실행 기록에서 initialize를 호출한다
        else:  # Terraform 실행 기록에서 앞 조건에 해당하지 않는 경우를 처리한다
            run = TerraformRunDetail.model_validate_json(args.snapshot.read_bytes(), strict=True)  # model_validate_json 호출 결과를 실행 값으로 사용한다
            selected_stack(run.stack_id)  # Terraform 실행 기록에서 selected_stack을 호출한다
            store.record(run)  # Terraform 실행 기록에서 record를 호출한다
            print(run.run_id)  # Terraform 실행 기록에서 print을 호출한다
    except (HTTPException, OSError, ValueError, psycopg.Error) as exc:  # Terraform 실행 기록에서 HTTPException, OSError, ValueError을 받아 처리한다
        parser.exit(1, f"Could not process Terraform history ({type(exc).__name__}).\n")  # Terraform 실행 기록에서 exit을 호출한다


if __name__ == "__main__":  # 이름 값이 비교 기준과 일치하는지 확인한다
    main()  # Terraform 실행 기록에서 main을 호출한다
