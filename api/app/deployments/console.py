"""배포 콘솔 스트림의 권한을 확인하고 로그를 전송한다."""

import asyncio
import json
import logging
import re
import sqlite3
from time import monotonic
from fastapi import Header, HTTPException, Query, Request, APIRouter
from fastapi.responses import StreamingResponse
from ..auth import session_is_active
from ..core.http import error, mode
from ..deployment_console import MAX_CURSOR, ConsoleSpool, console_directory, spool_path
from ..stacks import selected_stack


logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/api/stacks/{stack_id}/console/stream")
async def deployment_console(stack_id: str, request: Request,
                             last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
                             after: int | None = Query(default=None, ge=0, le=MAX_CURSOR)):
    if mode() != "prod":
        raise error(409, "DEPLOY_CONSOLE_DISABLED", "운영 배포 콘솔은 prod 환경에서 연결됩니다.")
    await asyncio.to_thread(selected_stack, stack_id)
    if (directory := console_directory()) is None:
        raise error(503, "DEPLOY_CONSOLE_UNCONFIGURED", "배포 콘솔 기록 디렉터리를 설정하세요.")
    if last_event_id and (not re.fullmatch(r"[0-9]{1,19}", last_event_id) or int(last_event_id) > MAX_CURSOR):
        raise error(400, "DEPLOY_CONSOLE_CURSOR_INVALID", "배포 콘솔 이벤트 ID를 확인하세요.")
    spool = ConsoleSpool(spool_path(directory, stack_id))
    cursor = int(last_event_id) if last_event_id else after
    session_digest = getattr(request.state, "console_session_digest", None)

    async def stream():
        position = cursor
        heartbeat = monotonic()
        check_session_at = heartbeat + 5
        yield f"retry: 1000\nevent: ready\ndata: {json.dumps({'stack_id': stack_id})}\n\n"
        while not await request.is_disconnected():
            if session_digest is not None and monotonic() >= check_session_at:
                try:
                    if not await asyncio.to_thread(session_is_active, session_digest):
                        return
                except HTTPException:
                    return
                check_session_at = monotonic() + 5
            try:
                reset, rows = await asyncio.to_thread(spool.read, position)
            except sqlite3.Error as exc:
                logger.warning("Deployment console read failed with %s", type(exc).__name__)
                return
            if reset:
                yield 'event: reset\ndata: {"reason":"history_unavailable"}\n\n'
            if rows:
                for position, kind, payload in rows:
                    yield f"id: {position}\nevent: {kind}\ndata: {payload}\n\n"
                heartbeat = monotonic()
                continue
            if monotonic() - heartbeat >= 10:
                yield ": keepalive\n\n"
                heartbeat = monotonic()
            await asyncio.sleep(0.35)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={
        "Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no",
    })
