"""Release history reported by the host worker of this management VM."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from fastapi import APIRouter, HTTPException, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .ansible_workflow import TEAM_IMAGE_REF, TEAM_VERSION

router = APIRouter(prefix="/api/management")
WEB_IMAGE = "^" + TEAM_IMAGE_REF.format(repo="web") + "$"
API_IMAGE = "^" + TEAM_IMAGE_REF.format(repo="api") + "$"


class Images(BaseModel):
    model_config = ConfigDict(extra="forbid")
    web: str = Field(pattern=WEB_IMAGE)
    api: str = Field(pattern=API_IMAGE)
    worker: str = Field(pattern=API_IMAGE)
    ansible: str = Field(pattern=API_IMAGE)


class Release(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(pattern="^" + TEAM_VERSION.pattern + "$")
    source: str = Field(pattern=r"^[a-f0-9]{40}$")
    confirmed_at: AwareDatetime
    images: Images


@router.get("/releases")
def release_history(response: Response) -> list[Release]:
    response.headers["Cache-Control"] = "no-store"
    directory = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")
    if not directory:
        return []
    path = Path(directory) / "workspace.sqlite3"
    if not path.is_file():
        return []
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='console_releases'").fetchone():
                return []
            rows = db.execute("SELECT confirmed_at, release FROM console_releases ORDER BY sequence DESC LIMIT 20")
            return [Release(confirmed_at=stamp, **json.loads(data)) for stamp, data in rows]
    except (sqlite3.Error, TypeError, ValueError):
        raise HTTPException(503, "이 VM의 업데이트 이력을 읽지 못했습니다.",
                            headers={"Cache-Control": "no-store"}) from None
