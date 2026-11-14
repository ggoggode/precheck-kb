"""에러 형식: {"error": {code, message, request_id}}. 422는 400 INVALID_INPUT으로 대체."""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from kb.observability import resolve_request_id
from schemas import ErrorBody, ErrorResponse


def error_response(status: int, code: str, message: str, request_id: str | None) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message, request_id=resolve_request_id(request_id)))
    return JSONResponse(status_code=status, content=body.model_dump(mode="json"))


class NotFoundError(Exception):
    def __init__(self, message: str):
        self.message = message


class InvalidInputError(Exception):
    """Semantically invalid input that pydantic cannot catch (e.g. an unregistered law code) → 400 INVALID_INPUT."""

    def __init__(self, message: str):
        self.message = message


class UpstreamError(RuntimeError):
    """A dependency (e.g. the classifier's LLM API) failed or returned unusable output → 502 HTTP_ERROR."""


def install(app: FastAPI) -> None:
    @app.exception_handler(UpstreamError)
    async def _upstream(_: Request, exc: UpstreamError) -> JSONResponse:
        return error_response(502, "HTTP_ERROR", f"upstream error: {exc}", None)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        body = exc.body
        rid = body.get("request_id") if isinstance(body, dict) else None
        details = "; ".join(
            f"{'.'.join(str(p) for p in e.get('loc', ()))}: {e.get('msg')}" for e in exc.errors()
        )
        return error_response(400, "INVALID_INPUT", details or "invalid input", rid if isinstance(rid, str) else None)

    @app.exception_handler(InvalidInputError)
    async def _invalid(_: Request, exc: InvalidInputError) -> JSONResponse:
        return error_response(400, "INVALID_INPUT", exc.message, None)

    @app.exception_handler(NotFoundError)
    async def _not_found(_: Request, exc: NotFoundError) -> JSONResponse:
        return error_response(404, "NOT_FOUND", exc.message, None)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
        return error_response(exc.status_code, code, str(exc.detail), None)
