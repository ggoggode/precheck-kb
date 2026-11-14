"""request_id와 구간별 소요 시간. 요청마다 구조화된 JSON 로그 한 줄을 남긴다(응답·계약에는 포함하지 않음).

나중에는 kb.request_logs 테이블로 저장할 예정이다.
- resolve_request_id(): request_id를 정하는 유일한 지점 (없으면 생성)
- stage(name): 구간 시간을 재는 헬퍼
- timing_middleware: 요청이 끝나면 로그 한 줄을 남긴다
"""
import json
import logging
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from fastapi import Request



def _stdout_logger(name: str) -> logging.Logger:
    log = logging.getLogger(name)
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)
    return log


logger = _stdout_logger("kb.request")
startup_logger = _stdout_logger("kb.startup")


@dataclass
class RequestTimer:
    request_id: str | None = None
    stages: dict[str, float] = field(default_factory=dict)


_current: ContextVar[RequestTimer | None] = ContextVar("kb_request_timer", default=None)


def resolve_request_id(request_id: str | None = None) -> str:
    rid = request_id or uuid.uuid4().hex
    timer = _current.get()
    if timer is not None and timer.request_id is None:
        timer.request_id = rid
    return rid


def current_request_id() -> str | None:
    """request_id of the request being served (None outside a request)."""
    timer = _current.get()
    return timer.request_id if timer is not None else None


@contextmanager
def stage(name: str):
    start = time.perf_counter()
    try:
        yield
    finally:
        timer = _current.get()
        if timer is not None:
            timer.stages[name] = round(timer.stages.get(name, 0.0) + (time.perf_counter() - start) * 1000, 3)


async def timing_middleware(request: Request, call_next):
    timer = RequestTimer()
    token = _current.set(timer)
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        _current.reset(token)
        logger.info(json.dumps({
            "event": "request",
            "request_id": timer.request_id,
            "method": request.method,
            "path": request.url.path,
            "status": status,
            "duration_ms": round((time.perf_counter() - start) * 1000, 3),
            "stages": timer.stages,
        }, ensure_ascii=False))
