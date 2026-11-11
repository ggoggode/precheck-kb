# precheck-kb

PreCheck 근거 검색·처리 유형 판정 서비스, 개인정보 법령/안내서/사례 지식베이스(KB) 기반 RAG 검색 API

PreCheck는 B2C 커머스·멤버십 플랫폼용 개인정보 처리 사전 점검 도우미이고, 이 저장소는 그중 1번 파트다. KB에는 공개 법령·안내서·사례만 담는다. 사내 문서는 3번 파트 DB 소관이다.

> **기본(`KB_MODE=dummy`)은 더미 서버다.** `kb/data/`의 fixture와 메모리 job으로 API 10개의 입출력 계약을 제공한다.
> **`KB_MODE=real`** 은 Postgres + pgvector에 적재한 공개 법령·안내서·판례로 `/search`·`/kb/chunks`·related·history·documents를 실제로 조회한다(벡터 검색 + 인용 확장, 분류기·적재 job은 아직 더미). 아래 "실제 KB 빠른 시작" 참고.
>
> ⚠️ 더미 fixture의 **원문(text)과 날짜는 모두 가짜**다. 모든 `text`는 `[DUMMY]`로 시작하며 실제 법령·안내서·판례·결정문 원문이 아니다. 법적 판단에 쓰지 말 것.
>
> 적재 job은 메모리에만 있어서 **서버를 재시작하면 초기화**된다(실패 예시 `job_sample_failed`만 남음).

## 엔드포인트 (10개)

| | 설명 |
|---|---|
| `POST /search` | 근거 검색. `current`·`pending`만, source_type별 검색 순위(실제 모드: 벡터 + 인용 확장 RRF)로 `top_k_per_source`개(법령·시행령은 조당 최대 2개). 응답은 소스별 1위들, 2위들 … 순으로 교차 배치(같은 자리: 법령 > 시행령 > 고시 > 안내서 > 질의응답 > 사례). `score`는 코사인 유사도 |
| `POST /classify` | 처리 유형·이탈 요인·법적 요구사항·분기 판정 (가능/불가는 3번 소관). 입력에 없는 인용은 제거하고 evidence_strength 재계산 |
| `GET /kb/chunks/{chunk_id}` | 청크 원문 조회 (모든 status, `score=null`) |
| `GET /kb/chunks/{chunk_id}/related` | **[provisional]** 위임 조문·안내서 절·사례 |
| `GET /kb/articles/{article_key}/history` | **[provisional]** 조 단위 개정 이력 (항 키는 조로 자름, 최신순) |
| `GET /kb/documents` | 문서 목록 (`?source_type=`) |
| `POST /kb/documents` | 문서 업로드 (multipart, guide/qa/decision/dispute/precedent) → 202 job |
| `POST /kb/laws/sync` | 법령 동기화 → 202 job (body 생략 시 등록된 법령 전체) |
| `GET /kb/jobs/{job_id}` | 적재 job 상태 |
| `GET /health` | 헬스체크 |

[provisional] API는 법령 API를 확인한 뒤 형식이 바뀔 수 있다. 확정 조건은 다음과 같다.
- history: 법령 API의 조별 개정 데이터를 검증하면 확정한다.
- related: (1) 법령 API에서 위임 데이터(3단 비교)를 쓸 수 있고, (2) 사례 인용 추출이 쓸 만한 수준이 되면 확정한다. 우선순위 P2라 빠질 수 있다.

계약은 `schemas/`(Pydantic)가 기준이다. 다른 파트는 `from schemas import Evidence, ClassifyResult, ...`로 가져다 쓴다.
계약 확인은 실행 중인 서버의 OpenAPI 문서(`/docs`)와 `tests/contract/`를 본다.

## 로컬 실행

Python 3.12 이상.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt   # 런타임만: requirements.txt
.venv/bin/uvicorn kb.main:app --reload          # http://localhost:8000/docs
.venv/bin/python -m pytest -q                   # 계약 테스트
```

## 실제 KB 빠른 시작

Docker, `.venv`(위 로컬 실행), 국가법령정보 OC 키(호출 IP 등록), OpenAI API 키가 필요하다. 수집할 문서·파싱 규칙은 `data/sources.yaml`(manifest)에 있다.

```bash
cp .env.example .env            # 1. LAW_OC, OPENAI_API_KEY, POSTGRES_PASSWORD, DATABASE_URL 채우기 (커밋 금지)
make db-up                      # 2. Postgres 16 + pgvector 컨테이너
make migrate                    # 3. db/migrations/*.sql 적용 (EMBED_DIM이 벡터 차원)
# 4. 안내서 PDF를 받아 이름을 맞춰 둔다 (커밋 금지, 무단전재 금지)
#    data/raw/GUIDE_UNIFIED/v2025-07.pdf  data/raw/SPAM_GUIDE/v2025-12.pdf  data/raw/QA/v2025-12.pdf
make ingest-sample              # 5. fetch → parse → chunk → load (+임베딩), 샘플 993개 청크
make run                        # 6. 서버(:8000). 시작할 때 .env를 읽고 kb_mode·저장소 클래스를 한 줄 로그로 남김
```

`make test-db`는 `_test` DB에 fixture를 적재해 계약 테스트를 실제 저장소로 다시 돌린다.

검색 평가: `make eval-search [LABEL=A+B]` → `data/eval/qa_gold.jsonl`(QA 목차 99문항 + smoke, 커밋 안 함)로 baseline·v2 기본값(`LABEL=v2-default`)·플래그 조합 비교. 플래그: `KB_SEARCH_CITATION_EXPANSION`(A, 기본 on — `false`로 끄면 v1 벡터만), `KB_SEARCH_TERM_EXPANSION`(B)·`KB_SEARCH_HYBRID`(C, 기본 off, 개발 의존성·`data/dicts` 필요라 Docker 이미지에서는 못 켬). 평가셋은 QA PDF를 받은 뒤 `.venv/bin/python scripts/build_qa_gold.py`로 만든다(정답은 커밋된 `data/eval/qa_gold_keys.jsonl`, 질문은 PDF에서).

단계별로 돌리기: `.venv/bin/python -m ingest {fetch|parse|chunk|load|all} [--doc CODE] [--sample] [--reembed]`. 다시 청킹·재임베딩은 `make reindex`.
PDF와 `data/raw`·`data/parsed`·`data/chunks`는 커밋하지 않는다(파이프라인으로 다시 만든다).

## Docker 실행

```bash
docker build -t precheck-kb:dummy .
docker run --rm -p 8000:8000 precheck-kb:dummy   # http://localhost:8000/docs
```

## curl 예시

fixture 시나리오(더미 모드 기준): "제휴 카드사와 공동 경품 이벤트, 응모자 정보를 카드사에 넘겨도 되나"

**검색**: 법령·판례만, 소스별 2개

```bash
curl -s -X POST localhost:8000/search -H 'content-type: application/json' \
  -d '{"query":"응모자 정보를 카드사에 넘겨도 되나","filters":{"source_types":["law","precedent"]},"top_k_per_source":2}'
```

**판정**: `counterparty_use=own_use`이면 미확정 쟁점이 `provide`로 확정된다(`delegated_only`이면 `entrust`). 근거를 하나만 넣었으므로, 그 근거를 인용하지 않는 쟁점은 `insufficient`(`citation_not_in_evidence`)로 옮겨진다.

```bash
curl -s -X POST localhost:8000/classify -H 'content-type: application/json' \
  -d '{"query":"응모자 정보를 카드사에 넘겨도 되나","slots":{"counterparty_use":"own_use"},"evidences_with_labels":[{"chunk_id":"PIPA:17:1@v2023-09-15"}],"request_id":"req-001"}'
```

**청크 조회**

```bash
curl -s localhost:8000/kb/chunks/PREC:2016do13263:s2
```

**[provisional] 개정 이력** (항 키 → 조 단위)

```bash
curl -s localhost:8000/kb/articles/PIPA:17:1/history
```

**[provisional] 관련 근거**

```bash
curl -s localhost:8000/kb/chunks/PIPA:17:1@v2023-09-15/related
```

**문서 목록**

```bash
curl -s 'localhost:8000/kb/documents?source_type=guide'
```

**법령 동기화 → job 조회**

```bash
JOB=$(curl -s -X POST localhost:8000/kb/laws/sync -H 'content-type: application/json' -d '{"law_codes":["PIPA"]}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["job_id"])')
curl -s localhost:8000/kb/jobs/$JOB
```

**문서 업로드** (law·decree·notice는 400)

```bash
curl -s -X POST localhost:8000/kb/documents \
  -F file=@guide.pdf -F title='통합 안내서' -F source_type=guide -F law_area=pipa -F published_date=2025-07-01
```

**실패 job 예시**

```bash
curl -s localhost:8000/kb/jobs/job_sample_failed
```

에러 형식은 `{"error":{"code","message","request_id"}}`다.
- 400 `INVALID_INPUT`: 검증 실패
- 404 `NOT_FOUND`: 없는 ID
- `HTTP_ERROR`: 그 밖의 HTTP 에러
