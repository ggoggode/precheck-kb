"""precheck-kb API. KB_MODE=real(기본 사용 경로): Postgres + pgvector 검색. 판정은 CLASSIFIER_MODE=llm이면 LLM
(CLASSIFY_VERSION=v2 기본), 아니면 고정 예시. 법령 동기화 job(/kb/laws/sync)은 실제(ingest 파이프라인 + kb.ingest_jobs), 문서 업로드는 고정 예시.
연동 규칙: INTEGRATION.md, 스냅샷: openapi.json.
KB_MODE=dummy(오프라인 모드): 모든 응답이 kb/data fixture와 메모리 job. DB·API 키 없이 계약 테스트·프론트 작업용."""
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI

from kb import api_text, deps, errors
from kb.observability import startup_logger, timing_middleware
from kb.routers import chunks, classify, documents, jobs, laws, search

ENV_FILE = Path(__file__).parents[1] / ".env"


def startup(env_file: Path = ENV_FILE) -> str:
    """.env가 있으면 읽고(이미 설정된 환경변수가 우선, override=False) 저장소를 만들어 한 줄 남긴다.
    import 시점이 아니라 lifespan에서 부른다: 테스트가 kb.main을 import해도 .env(KB_MODE=real 등)를 읽지 않게."""
    if env_file.is_file():
        load_dotenv(env_file, override=False)
    jobs = deps.get_job_service()
    line = (f"startup kb_mode={deps.kb_mode()} repository={type(deps.get_repository()).__name__} "
            f"classifier={type(deps.get_classifier()).__name__} jobs={type(jobs).__name__}")
    startup_logger.info(line)
    reap = getattr(jobs, "reap_on_startup", None)  # real jobs: queued/running rows from a dead process → failed
    if reap is not None:
        reaped = reap()
        if reaped:
            startup_logger.info(f"startup reaped {len(reaped)} unfinished ingest job(s): {', '.join(reaped)}")
    return line


@asynccontextmanager
async def lifespan(_app: FastAPI):
    startup()
    yield


app = FastAPI(
    title="precheck-kb",
    version="0.2.0",
    description=api_text.APP,
    lifespan=lifespan,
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
