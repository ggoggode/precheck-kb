"""유스케이스: 포트를 호출하고 계약 규칙(kb.domain)을 적용한다. 더미·실제 구현 공용."""
from kb import domain
from kb.errors import NotFoundError, new_request_id
from kb.ports import Classifier, DocumentUpload, EvidenceRepository, JobService
from schemas import (
    ClassifyRequest,
    ClassifyResponse,
    DocumentAccepted,
    DocumentInfo,
    Evidence,
    HistoryEntry,
    Job,
    JobAccepted,
    LawSyncRequest,
    Related,
    SearchRequest,
    SearchResponse,
    SourceType,
)


def search(req: SearchRequest, repo: EvidenceRepository) -> SearchResponse:
    hits = repo.search(req)
    picked = domain.select_search_results(hits.candidates, req.filters, req.top_k_per_source)
    return SearchResponse(query_tags=hits.query_tags, evidences=picked, request_id=req.request_id or new_request_id())


def classify(req: ClassifyRequest, classifier: Classifier, repo: EvidenceRepository) -> ClassifyResponse:
    rid = req.request_id or new_request_id()
    if not req.evidences_with_labels:
        result = domain.no_evidence_result(classifier.no_evidence_topic(req))
        return ClassifyResponse(**result.model_dump(), request_id=rid)
    input_ids = {e.chunk_id for e in req.evidences_with_labels}
    result = domain.verify_citations(classifier.classify(req), input_ids, classifier.issue_topic)
    cited = {c for i in result.issues for c in i.cited_chunk_ids}
    types = domain.input_source_types(req.evidences_with_labels, repo.source_types(cited))
    result = domain.recompute_strength(result, types)
    return ClassifyResponse(**result.model_dump(), request_id=rid)


def _chunk_or_404(chunk_id: str, repo: EvidenceRepository) -> Evidence:
    chunk = repo.get_chunk(chunk_id)
    if chunk is None:
        raise NotFoundError(f"chunk_id not found: {chunk_id}")
    return chunk


def get_chunk(chunk_id: str, repo: EvidenceRepository) -> Evidence:
    return _chunk_or_404(chunk_id, repo).model_copy(update={"score": None})


def get_related(chunk_id: str, repo: EvidenceRepository) -> Related:
    _chunk_or_404(chunk_id, repo)
    return repo.related(chunk_id)


def get_history(article_key: str, repo: EvidenceRepository) -> list[HistoryEntry]:
    entries = repo.history(domain.article_of(article_key))
    if entries is None:
        raise NotFoundError(f"article_key not found: {article_key}")
    return entries


def list_documents(source_type: SourceType | None, repo: EvidenceRepository) -> list[DocumentInfo]:
    return repo.list_documents(source_type)


def sync_laws(req: LawSyncRequest | None, jobs: JobService) -> JobAccepted:
    return JobAccepted(job_id=jobs.sync_laws(req).job_id, request_id=new_request_id())


def upload_document(upload: DocumentUpload, jobs: JobService) -> DocumentAccepted:
    document_id, job = jobs.upload_document(upload)
    return DocumentAccepted(document_id=document_id, job_id=job.job_id, request_id=new_request_id())


def get_job(job_id: str, jobs: JobService) -> Job:
    job = jobs.get(job_id)
    if job is None:
        raise NotFoundError(f"job_id not found: {job_id}")
    return job
