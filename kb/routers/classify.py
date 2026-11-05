from fastapi import APIRouter, Depends

from kb import service
from kb.deps import get_classifier, get_repository
from kb.ports import Classifier, EvidenceRepository
from schemas import ClassifyRequest, ClassifyResponse, ErrorResponse

router = APIRouter(tags=["classify"])


@router.post(
    "/classify",
    response_model=ClassifyResponse,
    response_model_by_alias=True,
    responses={400: {"model": ErrorResponse}},
)
def classify(
    req: ClassifyRequest,
    classifier: Classifier = Depends(get_classifier),
    repo: EvidenceRepository = Depends(get_repository),
) -> ClassifyResponse:
    """fixture 반환. 허용 동작: 빈 근거, counterparty_use 확정, 인용 검증(+evidence_strength 재계산)."""
    return service.classify(req, classifier, repo)
