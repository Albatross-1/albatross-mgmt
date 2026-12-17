"""실행 이력 모델과 저장소의 기존 가져오기 경로를 유지한다."""


import argparse
from pathlib import Path

import psycopg
from fastapi import HTTPException

from .database_settings import database_dsn
from .stacks import selected_stack

from .terraform.repository import (
    RunStatus,
    Identifier,
    EvidenceCode,
    ACTIVE,
    TerraformEvent,
    TerraformRun,
    TerraformRunDetail,
    TerraformRuns,
    TerraformRunStore,
)


def main():
    parser = argparse.ArgumentParser(description="Set up or import Terraform observations into the management database")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Apply the Terraform history schema")
    record = commands.add_parser("record", help="Import a trusted, normalized Terraform run snapshot")
    record.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    try:
        store = TerraformRunStore(database_dsn())
        if args.command == "init":
            store.initialize()
        else:
            run = TerraformRunDetail.model_validate_json(args.snapshot.read_bytes(), strict=True)
            selected_stack(run.stack_id)
            store.record(run)
            print(run.run_id)
    except (HTTPException, OSError, ValueError, psycopg.Error) as exc:
        parser.exit(1, f"Could not process Terraform history ({type(exc).__name__}).\n")


if __name__ == "__main__":
    main()
