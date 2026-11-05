from fastapi import APIRouter, Depends

from kb import api_text, service
from kb.deps import get_classifier, get_repository
from kb.ports import Classifier, EvidenceRepository
from schemas import ClassifyRequest, ClassifyResponse, ErrorResponse

router = APIRouter(tags=["classify"])


@router.post(
    "/classify",
    response_model=ClassifyResponse,
    description=api_text.CLASSIFY,
    responses={400: {"model": ErrorResponse}},
)
def classify(
    req: ClassifyRequest,
    classifier: Classifier = Depends(get_classifier),
    repo: EvidenceRepository = Depends(get_repository),
) -> ClassifyResponse:
    return service.classify(req, classifier, repo)
