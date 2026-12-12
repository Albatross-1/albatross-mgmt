"""HTTP contracts shared by management routes."""

import os
from typing import Literal

from fastapi import HTTPException, Response


def no_cache(response: Response):
    response.headers["Cache-Control"] = "no-store"


def error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def mode() -> Literal["dev", "prod"]:
    value = os.getenv("MGMT_ENV")
    if value == "dev" or value == "prod":
        return value
    raise error(503, "MGMT_ENV_INVALID", "백엔드의 MGMT_ENV를 dev 또는 prod로 설정하세요.")
