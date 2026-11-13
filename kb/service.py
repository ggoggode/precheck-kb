"""유스케이스: 포트를 호출하고 계약 규칙(kb.domain)을 적용한다. 더미·실제 구현 공용."""
from kb import domain
from kb.errors import NotFoundError
from kb.observability import resolve_request_id, stage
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
    rid = resolve_request_id(req.request_id)
    with stage("retrieve"):
        hits = repo.search(req)
    with stage("select"):
        cap = {"max_per_article": hits.max_per_article} if hits.max_per_article is not None else {}  # experiment knob
        picked = domain.select_search_results(hits.candidates, req.filters, req.top_k_per_source, hits.rank, **cap)
        if hits.reserved:  # search v3: guaranteed law/decree chunks after the quota (core paragraphs bypass one-per-조)
            picked = domain.append_reserved(picked, hits.reserved, hits.uncapped)
    return SearchResponse(query_tags=hits.query_tags, evidences=picked, request_id=rid)


def classify(req: ClassifyRequest, classifier: Classifier, repo: EvidenceRepository) -> ClassifyResponse:
    rid = resolve_request_id(req.request_id)
    if not req.evidences_with_labels:
        result = domain.no_evidence_result(classifier.no_evidence_topic(req))
        return ClassifyResponse(**result.model_dump(), request_id=rid)
    input_ids = domain.citable_ids(req.evidences_with_labels)  # is_valid=false는 인용 불가
    with stage("classify"):
        raw = classifier.classify(req)
    with stage("verify_citations"):
        result = domain.verify_citations(raw, input_ids, classifier.issue_topic)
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
    rid = resolve_request_id()
    with stage("ingest"):
        job = jobs.sync_laws(req)
    return JobAccepted(job_id=job.job_id, request_id=rid)


def upload_document(upload: DocumentUpload, jobs: JobService) -> DocumentAccepted:
    rid = resolve_request_id()
    with stage("ingest"):
        document_id, job = jobs.upload_document(upload)
    return DocumentAccepted(document_id=document_id, job_id=job.job_id, request_id=rid)


def get_job(job_id: str, jobs: JobService) -> Job:
    job = jobs.get(job_id)
    if job is None:
        raise NotFoundError(f"job_id not found: {job_id}")
    return job
