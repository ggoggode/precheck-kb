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
    responses={400: {"model": ErrorResponse},
               502: {"model": ErrorResponse, "description": "판정 LLM 호출 실패 또는 사용할 수 없는 출력(HTTP_ERROR)"}},
)
def classify(
    req: ClassifyRequest,
    classifier: Classifier = Depends(get_classifier),
    repo: EvidenceRepository = Depends(get_repository),
) -> ClassifyResponse:
    return service.classify(req, classifier, repo)
