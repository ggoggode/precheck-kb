import uuid
from datetime import date

from fastapi import APIRouter, File, Form, UploadFile

from kb import store
from kb.errors import new_request_id
from kb.fixtures import documents
from schemas import DocumentAccepted, DocumentInfo, ErrorResponse, JobKind, LawArea, SourceType, UploadSourceType

router = APIRouter(prefix="/kb", tags=["kb"])


@router.get("/documents", response_model=list[DocumentInfo], responses={400: {"model": ErrorResponse}})
def list_documents(source_type: SourceType | None = None) -> list[DocumentInfo]:
    """fixture 문서 목록. source_type이 있으면 그 값으로 거른다."""
    return [d for d in documents() if source_type is None or d.source_type == source_type]


@router.post(
    "/documents",
    status_code=202,
    response_model=DocumentAccepted,
    responses={400: {"model": ErrorResponse}},
)
def upload_document(
    file: UploadFile = File(...),
    title: str = Form(...),
    source_type: UploadSourceType = Form(..., description="guide|qa|decision|dispute|precedent. law·decree·notice는 400"),
    law_area: LawArea = Form(...),
    published_date: date = Form(...),
    source_url: str | None = Form(None),
    exclude_ids: str | None = Form(None, description="쉼표로 구분한 문자열"),
) -> DocumentAccepted:
    """더미: 파일을 저장하지 않고 메모리 job만 만든다(status=done)."""
    job = store.create_job(JobKind.document)
    return DocumentAccepted(document_id=f"DOC_{uuid.uuid4().hex[:12]}", job_id=job.job_id, request_id=new_request_id())
