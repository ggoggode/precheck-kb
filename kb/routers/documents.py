from datetime import date

from fastapi import APIRouter, Depends, File, Form, UploadFile

from kb import api_text, service
from kb.deps import get_job_service, get_repository
from kb.ports import DocumentUpload, EvidenceRepository, JobService
from schemas import DocumentAccepted, DocumentInfo, ErrorResponse, LawArea, SourceType, UploadSourceType

router = APIRouter(prefix="/kb", tags=["kb"])


@router.get("/documents", response_model=list[DocumentInfo], description=api_text.LIST_DOCUMENTS, responses={400: {"model": ErrorResponse}})
def list_documents(source_type: SourceType | None = None, repo: EvidenceRepository = Depends(get_repository)) -> list[DocumentInfo]:
    return service.list_documents(source_type, repo)


@router.post(
    "/documents",
    status_code=202,
    response_model=DocumentAccepted,
    description=api_text.UPLOAD_DOCUMENT,
    responses={400: {"model": ErrorResponse}},
)
def upload_document(
    file: UploadFile = File(...),
    title: str = Form(...),
    source_type: UploadSourceType = Form(..., description=api_text.UPLOAD_SOURCE_TYPE),
    law_area: LawArea = Form(...),
    published_date: date = Form(...),
    source_url: str | None = Form(None),
    exclude_ids: str | None = Form(None, description=api_text.EXCLUDE_IDS),
    jobs: JobService = Depends(get_job_service),
) -> DocumentAccepted:
    upload = DocumentUpload(
        filename=file.filename, file=file.file, title=title, source_type=SourceType(source_type),
        law_area=law_area, published_date=published_date, source_url=source_url, exclude_ids=exclude_ids,
    )
    return service.upload_document(upload, jobs)
