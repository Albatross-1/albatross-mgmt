"""배포 콘솔 스트림의 권한을 확인하고 로그를 전송한다."""  # 배포 콘솔 모듈의 책임을 문서화한다

import asyncio  # 배포 콘솔에 필요한 asyncio 모듈을 불러온다
import json  # 배포 콘솔에 필요한 json 모듈을 불러온다
import logging  # 배포 콘솔에 필요한 logging 모듈을 불러온다
import re  # 배포 콘솔에 필요한 re 모듈을 불러온다
import sqlite3  # 배포 콘솔에 필요한 sqlite3 모듈을 불러온다
from time import monotonic  # time에서 monotonic를 가져온다
from fastapi import Header, HTTPException, Query, Request, APIRouter  # fastapi에서 Header 등 5개 이름을 가져온다
from fastapi.responses import StreamingResponse  # fastapi.responses에서 StreamingResponse를 가져온다
from ..auth import session_is_active  # auth에서 session_is_active를 가져온다
from ..core.http import error, mode  # core.http에서 error, mode를 가져온다
from ..deployment_console import MAX_CURSOR, ConsoleSpool, console_directory, spool_path  # deployment_console에서 MAX_CURSOR 등 4개 이름을 가져온다
from ..stacks import selected_stack  # stacks에서 selected_stack을 가져온다


logger = logging.getLogger(__name__)  # 모듈 이름으로 배포 콘솔 로그를 구분한다
router = APIRouter()  # 배포 콘솔 요청을 묶을 라우터를 만든다


@router.get("/api/stacks/{stack_id}/console/stream")  # 배포 콘솔의 GET 요청을 아래 함수에 연결한다
async def deployment_console(stack_id: str, request: Request,  # 승인된 세션에 해당 스택의 실행 로그만 전송한다
                             last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),  # Header 호출 결과를 마지막 이벤트 ID 값으로 사용한다
                             after: int | None = Query(default=None, ge=0, le=MAX_CURSOR)):  # Query 호출 결과를 변경 후 값으로 사용한다
    if mode() != "prod":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        raise error(409, "DEPLOY_CONSOLE_DISABLED", "운영 배포 콘솔은 prod 환경에서 연결됩니다.")  # 배포 콘솔 처리를 중단하고 DEPLOY_CONSOLE_DISABLED 오류를 알린다
    await asyncio.to_thread(selected_stack, stack_id)  # 배포 콘솔에서 to_thread를 호출한다
    if (directory := console_directory()) is None:  # 디렉터리 값이 있는지 확인한다
        raise error(503, "DEPLOY_CONSOLE_UNCONFIGURED", "배포 콘솔 기록 디렉터리를 설정하세요.")  # 배포 콘솔 처리를 중단하고 DEPLOY_CONSOLE_UNCONFIGURED 오류를 알린다
    if last_event_id and (not re.fullmatch(r"[0-9]{1,19}", last_event_id) or int(last_event_id) > MAX_CURSOR):  # 마지막 이벤트 ID 조건이 성립하지 않는 경우를 처리한다
        raise error(400, "DEPLOY_CONSOLE_CURSOR_INVALID", "배포 콘솔 이벤트 ID를 확인하세요.")  # 배포 콘솔 처리를 중단하고 DEPLOY_CONSOLE_CURSOR_INVALID 오류를 알린다
    spool = ConsoleSpool(spool_path(directory, stack_id))  # ConsoleSpool 호출 결과를 spool 값으로 사용한다
    cursor = int(last_event_id) if last_event_id else after  # 조건에 맞춰 cursor을 선택한다
    session_digest = getattr(request.state, "console_session_digest", None)  # getattr 호출 결과를 세션 해시 값 값으로 사용한다

    async def stream():  # 배포 콘솔에서 stream 작업을 처리한다
        position = cursor  # 배포 콘솔의 position을 정한다
        heartbeat = monotonic()  # 현재 시점을 heartbeat 값으로 기록한다
        check_session_at = heartbeat + 5  # 배포 콘솔의 검사 세션 시각을 정한다
        yield f"retry: 1000\nevent: ready\ndata: {json.dumps({'stack_id': stack_id})}\n\n"  # 배포 콘솔 결과를 하나씩 넘기고 다음 호출을 기다린다
        while not await request.is_disconnected():  # 배포 콘솔의 반복을 계속할 조건을 확인한다
            if session_digest is not None and monotonic() >= check_session_at:  # 세션 해시 값 값이 있는지 확인한다
                try:  # 배포 콘솔 작업 중 발생할 예외를 이 범위에서 처리한다
                    if not await asyncio.to_thread(session_is_active, session_digest):  # await 조건이 성립하지 않는 경우를 처리한다
                        return  # 배포 콘솔 처리를 여기서 끝낸다
                except HTTPException:  # 배포 콘솔에서 HTTPException을 받아 처리한다
                    return  # 배포 콘솔 처리를 여기서 끝낸다
                check_session_at = monotonic() + 5  # 현재 시점을 검사 세션 시각 값으로 기록한다
            try:  # 배포 콘솔 작업 중 발생할 예외를 이 범위에서 처리한다
                reset, rows = await asyncio.to_thread(spool.read, position)  # reset, 조회한 행을 결과에서 나누어 받는다
            except sqlite3.Error as exc:  # 배포 콘솔에서 Error을 받아 처리한다
                logger.warning("Deployment console read failed with %s", type(exc).__name__)  # 배포 콘솔 처리 중 확인한 내용을 로그에 남긴다
                return  # 배포 콘솔 처리를 여기서 끝낸다
            if reset:  # reset 조건에 따라 배포 콘솔 처리를 나눈다
                yield 'event: reset\ndata: {"reason":"history_unavailable"}\n\n'  # 배포 콘솔 결과를 하나씩 넘기고 다음 호출을 기다린다
            if rows:  # 조회한 행 조건에 따라 배포 콘솔 처리를 나눈다
                for position, kind, payload in rows:  # 배포 콘솔에서 position, kind, payload를 하나씩 처리한다
                    yield f"id: {position}\nevent: {kind}\ndata: {payload}\n\n"  # 배포 콘솔 결과를 하나씩 넘기고 다음 호출을 기다린다
                heartbeat = monotonic()  # 현재 시점을 heartbeat 값으로 기록한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            if monotonic() - heartbeat >= 10:  # monotonic 조건에 따라 배포 콘솔 처리를 나눈다
                yield ": keepalive\n\n"  # 배포 콘솔 결과를 하나씩 넘기고 다음 호출을 기다린다
                heartbeat = monotonic()  # 현재 시점을 heartbeat 값으로 기록한다
            await asyncio.sleep(0.35)  # 배포 콘솔에서 sleep을 호출한다

    return StreamingResponse(stream(), media_type="text/event-stream", headers={  # StreamingResponse 호출 결과를 반환한다
        "Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no",  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    })  # deployment_console의 처리 범위를 닫는다
