"""HTTP contracts shared by management routes."""  # HTTP 응답의 용도와 사용 조건을 설명한다

import os  # HTTP 응답에 필요한 os 모듈을 불러온다
from typing import Literal  # typing에서 Literal을 가져온다

from fastapi import HTTPException, Response  # fastapi에서 HTTPException, Response를 가져온다


def no_cache(response: Response):  # 응답을 받아 HTTP 응답의 no_cache 작업을 처리한다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다


def error(status: int, code: str, message: str) -> HTTPException:  # HTTP 응답의 error 결과를 HTTPException 형식으로 반환한다
    return HTTPException(status_code=status, detail={"code": code, "message": message})  # HTTPException 호출 결과를 반환한다


def mode() -> Literal["dev", "prod"]:  # HTTP 응답의 mode 결과를 Literal["dev", "prod"] 형식으로 반환한다
    value = os.getenv("MGMT_ENV")  # 값을 MGMT_ENV에서 읽는다
    if value == "dev" or value == "prod":  # 값 값이 비교 기준과 일치하는지 확인한다
        return value  # 값을 호출부에 반환한다
    raise error(503, "MGMT_ENV_INVALID", "백엔드의 MGMT_ENV를 dev 또는 prod로 설정하세요.")  # HTTP 응답 처리를 중단하고 MGMT_ENV_INVALID 오류를 알린다
