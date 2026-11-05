from datetime import date

from fastapi import APIRouter, Depends, File, Form, UploadFile

from kb import service
from kb.deps import get_job_service, get_repository
from kb.ports import DocumentUpload, EvidenceRepository, JobService
from schemas import DocumentAccepted, DocumentInfo, ErrorResponse, LawArea, SourceType, UploadSourceType

router = APIRouter(prefix="/kb", tags=["kb"])


@router.get("/documents", response_model=list[DocumentInfo], responses={400: {"model": ErrorResponse}})
def list_documents(source_type: SourceType | None = None, repo: EvidenceRepository = Depends(get_repository)) -> list[DocumentInfo]:
    """fixture 문서 목록. source_type이 있으면 그 값으로 거른다."""
    return service.list_documents(source_type, repo)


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
    jobs: JobService = Depends(get_job_service),
) -> DocumentAccepted:
    """더미: 파일을 저장하지 않고 메모리 job만 만든다(status=done)."""
    upload = DocumentUpload(
        filename=file.filename, file=file.file, title=title, source_type=SourceType(source_type),
        law_area=law_area, published_date=published_date, source_url=source_url, exclude_ids=exclude_ids,
    )
    return service.upload_document(upload, jobs)
