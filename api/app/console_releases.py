"""Release history reported by the host worker of this management VM."""  # 콘솔 버전 이력의 용도와 사용 조건을 설명한다

import json  # 콘솔 버전 이력에 필요한 json 모듈을 불러온다
import os  # 콘솔 버전 이력에 필요한 os 모듈을 불러온다
import sqlite3  # 콘솔 버전 이력에 필요한 sqlite3 모듈을 불러온다
from contextlib import closing  # contextlib에서 closing을 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다

from fastapi import APIRouter, HTTPException, Response  # fastapi에서 APIRouter 등 3개 이름을 가져온다
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field  # pydantic에서 AwareDatetime 등 4개 이름을 가져온다

from .ansible_workflow import TEAM_IMAGE_REF, TEAM_VERSION  # ansible_workflow에서 TEAM_IMAGE_REF, TEAM_VERSION을 가져온다

router = APIRouter(prefix="/api/management")  # 콘솔 버전 이력 요청을 묶을 라우터를 만든다
WEB_IMAGE = "^" + TEAM_IMAGE_REF.format(repo="web") + "$"  # 콘솔 버전 이력의 Web 이미지를 정한다
API_IMAGE = "^" + TEAM_IMAGE_REF.format(repo="api") + "$"  # 콘솔 버전 이력의 API 이미지를 정한다


class Images(BaseModel):  # 콘솔 버전 이력 요청이나 응답에서 Images을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    web: str = Field(pattern=WEB_IMAGE)  # 콘솔 버전 이력에서 허용하는 입력 형식을 정규식으로 제한한다
    api: str = Field(pattern=API_IMAGE)  # 콘솔 버전 이력에서 허용하는 입력 형식을 정규식으로 제한한다
    worker: str = Field(pattern=API_IMAGE)  # 콘솔 버전 이력에서 허용하는 입력 형식을 정규식으로 제한한다
    ansible: str = Field(pattern=API_IMAGE)  # 콘솔 버전 이력에서 허용하는 입력 형식을 정규식으로 제한한다


class Release(BaseModel):  # 콘솔 버전 이력 요청이나 응답에서 Release를 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    version: str = Field(pattern="^" + TEAM_VERSION.pattern + "$")  # 콘솔 버전 이력에서 허용하는 입력 형식을 정규식으로 제한한다
    source: str = Field(pattern=r"^[a-f0-9]{40}$")  # 콘솔 버전 이력에서 허용하는 입력 형식을 정규식으로 제한한다
    confirmed_at: AwareDatetime  # confirmed_at 필드의 자료형을 지정한다
    images: Images  # 이미지 목록 필드의 자료형을 지정한다


@router.get("/releases")  # 콘솔 버전 이력의 GET 요청을 아래 함수에 연결한다
def release_history(response: Response) -> list[Release]:  # 콘솔 버전 이력에서 releases 경로의 GET 요청을 처리한다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    directory = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")  # 디렉터리를 MGMT_ANSIBLE_WEB_STATE_DIR에서 읽는다
    if not directory:  # 디렉터리 조건이 성립하지 않는 경우를 처리한다
        return []  # 콘솔 버전 이력 처리 결과를 호출부에 반환한다
    path = Path(directory) / "workspace.sqlite3"  # Path 호출 결과를 경로 값으로 사용한다
    if not path.is_file():  # path.is_file 조건이 성립하지 않는 경우를 처리한다
        return []  # 콘솔 버전 이력 처리 결과를 호출부에 반환한다
    try:  # 콘솔 버전 이력 작업 중 발생할 예외를 이 범위에서 처리한다
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:  # 콘솔 버전 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='console_releases'").fetchone():  # db.execute 조건이 성립하지 않는 경우를 처리한다
                return []  # 콘솔 버전 이력 처리 결과를 호출부에 반환한다
            rows = db.execute("SELECT confirmed_at, release FROM console_releases ORDER BY sequence DESC LIMIT 20")  # 콘솔 버전 이력 조회 결과에 포함할 열을 선택한다
            return [Release(confirmed_at=stamp, **json.loads(data)) for stamp, data in rows]  # 콘솔 버전 이력 처리 결과를 호출부에 반환한다
    except (sqlite3.Error, TypeError, ValueError):  # 콘솔 버전 이력에서 Error, TypeError, ValueError을 받아 처리한다
        raise HTTPException(503, "이 VM의 업데이트 이력을 읽지 못했습니다.",  # 콘솔 버전 이력에서 HTTPException을 호출부에 전달한다
                            headers={"Cache-Control": "no-store"}) from None  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
