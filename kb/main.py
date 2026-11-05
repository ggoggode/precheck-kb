"""precheck-kb 더미 서버. 실제 검색·임베딩·LLM 없음. fixture와 메모리 job으로 입출력 계약만 제공한다."""
from fastapi import FastAPI

from kb import errors
from kb.observability import timing_middleware
from kb.routers import chunks, classify, documents, jobs, laws, search

app = FastAPI(
    title="precheck-kb (dummy)",
    version="0.2.0",
    description=(
        "PreCheck 근거 검색·처리 유형 판정 API의 더미 서버. 응답은 모두 fixture이며 원문·날짜는 가짜다. "
        "[provisional] 표시된 history·related는 형식이 바뀔 수 있다."
    ),
)
errors.install(app)
app.middleware("http")(timing_middleware)
app.include_router(search.router)
app.include_router(classify.router)
app.include_router(chunks.router)
app.include_router(documents.router)
app.include_router(laws.router)
app.include_router(jobs.router)


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok"}


def _openapi() -> dict:
    """검증 실패는 400 INVALID_INPUT으로 돌려주므로 FastAPI 기본 422를 문서에서 뺀다."""
    if app.openapi_schema:
        return app.openapi_schema
    schema = FastAPI.openapi(app)
    for ops in schema["paths"].values():
        for op in ops.values():
            op.get("responses", {}).pop("422", None)
    comps = schema.get("components", {}).get("schemas", {})
    for name in ("HTTPValidationError", "ValidationError"):
        comps.pop(name, None)
    app.openapi_schema = schema
    return schema


app.openapi = _openapi
