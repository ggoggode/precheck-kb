# precheck-kb

PreCheck 근거 검색·처리 유형 판정 서비스, 개인정보 법령/안내서/사례 지식베이스(KB) 기반 RAG 검색 API

PreCheck는 B2C 커머스·멤버십 플랫폼용 개인정보 처리 사전 점검 도우미이고, 이 저장소는 그중 1번 파트다. KB에는 공개 법령·안내서·사례만 담는다. 사내 문서는 3번 파트 DB 소관이다.

`KB_MODE=real`로 실행하는 것이 기본 사용 경로다. Postgres + pgvector에 적재한 공개 법령·안내서·판례로 `/search`·`/kb/chunks`·related·history·documents를 조회한다(벡터 검색 + 인용 확장 + 법령·시행령 조당 1청크 + slots가 가리키는 핵심 조 보장, 검색 v3.1). 아래 "빠른 시작" 참고.

판정(`/classify`)은 `CLASSIFIER_MODE=llm`일 때 LLM 판정이고, 지정하지 않으면 고정 예시 응답이다(아래 "다른 파트 연동").

> **아직 고정 예시 응답인 엔드포인트**: `POST /kb/documents`·`/kb/laws/sync`·`/kb/jobs/{job_id}`(적재 job), 그리고 `CLASSIFIER_MODE`를 지정하지 않은 `/classify`. 실제 구현 예정이고, Swagger 설명에도 적혀 있다. 적재 job은 메모리에만 있어서 서버를 재시작하면 초기화된다(실패 예시 `job_sample_failed`만 남음). 법령 갱신은 지금은 `python -m ingest`로 한다.

> **오프라인 모드** (`KB_MODE=dummy`): DB·API 키 없이 `kb/data/`의 고정 예시 데이터와 메모리 job으로 API 10개 계약대로 응답한다. 계약 테스트와 프론트엔드 작업용. 이 모드의 원문(text)과 날짜는 가짜이고 모든 `text`가 `[DUMMY]`로 시작한다. 법적 판단에 쓰지 말 것. `KB_MODE`를 지정하지 않으면 이 모드다.

## 엔드포인트 (10개)

| | 설명 |
|---|---|
| `POST /search` | 근거 검색. `current`·`pending`만, source_type별 검색 순위(벡터 + 인용 확장 RRF)로 `top_k_per_source`개(법령·시행령은 조당 1개), 전체를 검색 순위 순으로(동점: 법령 > 시행령 > 고시 > 안내서 > 질의응답 > 사례), 그 뒤에 `slots`가 가리키는 처리 유형의 핵심 조(`data/tags/core.yaml`)를 보장으로 덧붙임(법령은 할당량을 넘을 수 있고, 핵심 항이 여럿인 조는 그 항을 모두 넣음). `score`는 코사인 유사도라 score 순이 아닐 수 있음 |
| `POST /classify` | 처리 유형·이탈 요인·법적 요구사항·분기 판정 (가능/불가는 3번 소관). 입력에 없는 인용과 `is_valid=false` 근거는 제거하고 evidence_strength 재계산. `CLASSIFIER_MODE=llm`이면 LLM 판정(v2 판정표 기본), 아니면 **고정 예시 응답**(인용 검증·재계산은 항상 적용). LLM 실패는 502 |
| `GET /kb/chunks/{chunk_id}` | 청크 원문 조회 (모든 status, `score=null`) |
| `GET /kb/chunks/{chunk_id}/related` | **[provisional]** 위임 조문·안내서 절·사례 |
| `GET /kb/articles/{article_key}/history` | **[provisional]** 조 단위 개정 이력 (항 키는 조로 자름, 최신순) |
| `GET /kb/documents` | 문서 목록 (`?source_type=`) |
| `POST /kb/documents` | 문서 업로드 (multipart, guide/qa/decision/dispute/precedent) → 202 job. **현재 고정 예시 응답**(파일은 적재 안 됨) |
| `POST /kb/laws/sync` | 법령 동기화 → 202 job (body 생략 시 등록된 법령 전체). **현재 고정 예시 응답** |
| `GET /kb/jobs/{job_id}` | 적재 job 상태. **현재 고정 예시 진행 상태** |
| `GET /health` | 헬스체크 |

[provisional] API는 법령 API를 확인한 뒤 형식이 바뀔 수 있다. 확정 조건은 다음과 같다.
- history: 법령 API의 조별 개정 데이터를 검증하면 확정한다.
- related: (1) 법령 API에서 위임 데이터(3단 비교)를 쓸 수 있고, (2) 사례 인용 추출이 쓸 만한 수준이 되면 확정한다. 우선순위 P2라 빠질 수 있다.

계약은 `schemas/`(Pydantic)가 기준이다. 다른 파트는 `from schemas import Evidence, ClassifyResult, ...`로 가져다 쓴다.
계약 확인은 실행 중인 서버의 OpenAPI 문서(`/docs`)와 `tests/contract/`를 본다.

## 다른 파트 연동

- 연동 규칙·API 예시·파트별 체크리스트: **[INTEGRATION.md](INTEGRATION.md)** — 스키마가 말하지 못하는 의미(chunk_id 형식, 분기·insufficient 해석, 라벨 규칙)의 기준.
- 계약 스냅샷: `openapi.json` — 서버 없이 읽는 OpenAPI 문서(`make openapi`로 갱신, 오래되면 `make test`가 실패).
- 서버 없이 테스트: `tests/fixtures/shared/*.json`의 `request`/`response` 짝(실제 KB·LLM 판정 응답)을 mock으로 쓴다.
- 실제 판정: `.env`에 `CLASSIFIER_MODE=llm`, `CLASSIFY_MODEL`(예 `gpt-4.1-mini`), `OPENAI_API_KEY`. 미지정 시 `/classify`는 고정 예시 응답.

## 빠른 시작

Python 3.12 이상, Docker, 국가법령정보 OC 키(호출 IP 등록), OpenAI API 키가 필요하다. 수집할 문서·파싱 규칙은 `data/sources.yaml`(manifest, 아래 "데이터 출처").

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt   # 런타임만: requirements.txt
cp .env.example .env            # 1. KB_MODE=real, LAW_OC, OPENAI_API_KEY, POSTGRES_PASSWORD, DATABASE_URL 채우기 (커밋 금지)
make db-up                      # 2. Postgres 16 + pgvector 컨테이너
make migrate                    # 3. db/migrations/*.sql 적용 (EMBED_DIM이 벡터 차원)
# 4. 안내서 PDF를 받아 이름을 맞춰 둔다 (커밋 금지, 무단전재 금지)
#    data/raw/GUIDE_UNIFIED/v2025-07.pdf  data/raw/SPAM_GUIDE/v2025-12.pdf  data/raw/QA/v2025-12.pdf
make ingest-sample              # 5. fetch → parse → chunk → load (+임베딩), 샘플 993개 청크
make run                        # 6. 서버 http://localhost:8000/docs. 시작할 때 .env를 읽고 kb_mode·저장소 클래스를 한 줄 로그로 남김
```

테스트: `make test`(빠른 테스트, DB·네트워크 없음, 오프라인 모드로 계약 확인), `make test-db`(아래).
오프라인 모드로만 띄우기: `KB_MODE=dummy .venv/bin/uvicorn kb.main:app --reload` (DB·키 불필요).

`make test-db`는 `_test` DB에 fixture를 적재해 계약 테스트를 실제 저장소로 다시 돌린다.

검색 평가: `make eval-search [LABEL=v3]` → `data/eval/qa_gold.jsonl`(QA 목차 99문항 + smoke, 커밋 안 함)로 버전(`baseline`·`v2-default`·`v2.1`·`v2.1-cap1`·`v3`)·플래그 조합 비교(QA 질의에는 슬롯이 없어 v3 = v2.1-cap1). 기본은 오프라인: 질의 임베딩 캐시(`data/eval/results/query_embeddings.json`)에 없는 질의가 있으면 API를 부르지 않고 실패하고, `ONLINE=1`을 붙여야 유료 임베딩 호출을 한다. 플래그: `KB_SEARCH_CITATION_EXPANSION`(A, 기본 on — `false`로 끄면 v1 벡터만), `KB_SEARCH_TERM_EXPANSION`(B)·`KB_SEARCH_HYBRID`(C, 기본 off, 개발 의존성·`data/dicts` 필요라 Docker 이미지에서는 못 켬), `KB_SEARCH_SLOT_ENRICHMENT`(D, 기본 off: 슬롯 → 조문 용어 두 번째 질의를 법령·시행령에 돌려 RRF 융합, `data/dicts` 필요), `KB_SEARCH_TAG_INJECTION`(E, 기본 off: 슬롯 후보 유형으로 태그된 법령 조를 할당량 뒤에 보장), `KB_SEARCH_CORE_FIRST`(E2, **기본 on, v3**: `data/tags/core.yaml`의 핵심 조를 먼저 보장하고 한 조 안에서는 핵심 항을 고름; `false`면 v2.1처럼), `KB_SEARCH_GUIDE_INJECTION`(G, 기본 off: 유형별 태그 안내서 청크 1개 보장), `KB_SEARCH_MAX_PER_ARTICLE`(법령·시행령 조당 청크 수, **기본 1, v3**; 2 = 계약 상한 = v2.1).

엔드투엔드 평가: `make eval-e2e [ONLINE=1] [E2E_ARGS="--max-per-article 1 --core-first --runs 3 --no-cache"]` → 시나리오 7문항을 질의+슬롯 → `/search`(k=3; 플래그 없음 = v2.1, 위 두 플래그 = v3) → 라벨 흉내 → `/classify`로 돌려 조·항 커버리지(`gold_article_keys`·`gold_chunk_keys`)와 판정 통과를 고정 근거 평가와 비교한다(`--search-only`는 무료). 결과 파일은 호출마다 다시 써서 중간에 죽어도 유료 호출 결과가 남는다. 결과·결론은 `docs/human/experiments.md` "엔드투엔드 평가". 평가셋은 QA PDF를 받은 뒤 `.venv/bin/python scripts/build_qa_gold.py`로 만든다(정답은 커밋된 `data/eval/qa_gold_keys.jsonl`, 질문은 PDF에서).

판정 평가: `make eval-classify [ONLINE=1]` → `data/eval/classify_gold.jsonl`(개발 시나리오 7문항, 튜닝에 사용)을 LLM 판정으로 채점(`CLASSIFY_MODEL`, `CLASSIFY_VERSION=v1|v2`). 홀드아웃 `data/eval/classify_holdout.jsonl`(6문항, 한 번만 실행)은 `scripts/eval_e2e.py --gold data/eval/classify_holdout.jsonl`로. 기본은 오프라인(응답 캐시 없으면 실패). 결과·판 선택 규칙은 `docs/human/experiments.md`·`versions.md`.

연동 산출물: `make openapi`(스냅샷 `openapi.json`, 오래되면 `make test`가 실패), `make fixtures ONLINE=1`(`tests/fixtures/shared/`에 실제 KB·LLM 판정 응답, 임베딩 4회 + 판정 4회 유료 호출).

단계별로 돌리기: `.venv/bin/python -m ingest {fetch|parse|chunk|load|all} [--doc CODE] [--sample] [--reembed]`. 다시 청킹·재임베딩은 `make reindex`.
PDF와 `data/raw`·`data/parsed`·`data/chunks`는 커밋하지 않는다(파이프라인으로 다시 만든다).

## 데이터 출처

`data/sources.yaml`(manifest) 기준. 키·OC 값은 여기에 적지 않는다(`.env`에만).

### 자동 수집 (국가법령정보 Open API)

필요한 것: `.env`의 `LAW_OC`(open.law.go.kr 공동활용 신청으로 받은 OC), 호출하는 서버의 IP 등록. `make ingest-sample`의 fetch 단계가 받는다.

| 자료명 | target | 수집 기준 | 비고 |
|---|---|---|---|
| 개인정보 보호법 | `law` | 현행(현행연혁코드=현행), 시행일자로 저장 | 적재됨 |
| 개인정보 보호법 시행령 | `law` | 현행(현행연혁코드=현행), 시행일자로 저장 | 적재됨 |
| 정보통신망 이용촉진 및 정보보호 등에 관한 법률 | `law` | 현행(현행연혁코드=현행), 시행일자로 저장 | 적재됨, 일부 조만(`acquisition.select`) |
| 정보통신망법 시행령 (광고성 정보 관련 조문) | `law` | 현행(현행연혁코드=현행), 시행일자로 저장 | 미적재, 일부 조만(조 TBD) |
| 표준 개인정보 보호지침 (고시) | `admrul` | 현행(fetcher 미지원) | 미적재 |
| 대법원 2016도13263 (경품 행사 응모 정보의 제3자 제공) | `prec` | 사건번호 정확히 일치, 선고일자 | 적재됨 |

### 직접 다운로드

사람이 받아 `save_path` 이름으로 저장한다(fetch는 파일이 있는지만 확인). 적재됨 = `in_sample: true`.

| 자료명 | 발행기관 | 판/버전 | 다운로드 위치 | 저장 경로 | 비고 |
|---|---|---|---|---|---|
| 개인정보 처리 통합 안내서 | 개인정보보호위원회 | v2025-07 | <https://pipc.go.kr/np/cop/bbs/selectBoardArticle.do?bbsId=BS217&mCode=D010030000&nttId=11352#LINK> | `data/raw/GUIDE_UNIFIED/v2025-07.pdf` | 적재됨; 무단전재 금지, 가공·인용 시 출처 표시 |
| 불법스팸 방지를 위한 정보통신망법 안내서 | 한국인터넷진흥원(KISA) | v2025-12 | <https://www.kisa.or.kr/2060301/form?postSeq=19> | `data/raw/SPAM_GUIDE/v2025-12.pdf` | 적재됨; 출처 표시 확인 필요 |
| 개인정보 처리방침 작성지침 | 개인정보보호위원회 | v2025-04 | <https://www.privacy.go.kr/front/search/search.do?searchTab=FILE&displaySize=10&page=1&andSearch=N&parSearch=&searchTerm=%EA%B0%9C%EC%9D%B8%EC%A0%95%EB%B3%B4%20%EC%B2%98%EB%A6%AC%EB%B0%A9%EC%B9%A8%20%EC%9E%91%EC%84%B1%EC%A7%80%EC%B9%A8> | `data/raw/POLICY_GUIDE/v2025-04.pdf` | 미적재; 무단전재 금지, 가공·인용 시 출처 표시 |
| 개인정보 처리 위·수탁 안내서 (구판) | 개인정보보호위원회 | v2020-12 | <https://pipc.go.kr/np/cop/bbs/selectBoardArticle.do?bbsId=BS217&mCode=D010030000&nttId=7040> | `data/raw/GUIDE_ENTRUST/v2020-12.pdf` | 미적재; kb_status=superseded |
| 개인정보 질의응답 모음집 | 개인정보보호위원회(개인정보 포털) | v2025-12 | <https://www.privacy.go.kr/front/search/search.do?searchTab=FILE&displaySize=10&page=1&andSearch=N&parSearch=&searchTerm=%EA%B0%9C%EC%9D%B8%EC%A0%95%EB%B3%B4%20%EC%A7%88%EC%9D%98> | `data/raw/QA/v2025-12.pdf` | 적재됨; 무단전재 금지, 가공·인용 시 출처 표시 |
| 개인정보위 결정문 - 마케팅 동의 필수 설정·포괄 동의 처분 | 개인정보보호위원회 | 미정 | <https://www.pipc.go.kr/np/default/agenda.do?mCode=E030010000> | `data/raw/DEC/{의안번호}.pdf` | 미적재; 공개 결정문; 파일명은 의안번호 |
| 개인정보위 결정문 - 다른 목적으로 받은 정보의 마케팅 이용 처분 (카드사) | 개인정보보호위원회 | 미정 | <https://www.pipc.go.kr/np/default/agenda.do?mCode=E030010000> | `data/raw/DEC/{의안번호}.pdf` | 미적재; 파일명은 의안번호 |
| 개인정보 분쟁조정 사례 (공공데이터) | 공공데이터포털(개인정보 분쟁조정 사례) | 미정 | <https://www.data.go.kr/biz/dcat/metadata/15149462.do> | `data/raw/DISPUTE/latest.csv` | 미적재 |

발행기관은 다운로드 사이트 기준(manifest에 발행기관 필드는 없음).

### 커밋하지 않는 것과 다시 만드는 법

- `data/raw/`(법령 API 응답, PDF), `data/parsed/`, `data/chunks/`, `data/eval/results/`
- `data/eval/qa_gold.jsonl`: 질의응답 모음집 질문 원문을 인용함(무단전재 금지 자료). 커밋하는 건 정답 키 `data/eval/qa_gold_keys.jsonl`(id·정답 조·목차 위치만)

```bash
# 1. 위 "직접 다운로드" 표의 PDF를 저장 경로에 둔다 (적재됨 3개: GUIDE_UNIFIED, SPAM_GUIDE, QA)
make ingest-sample                           # 2. fetch → parse → chunk → load
.venv/bin/python scripts/build_qa_gold.py    # 3. 키 파일 + QA PDF 목차 → data/eval/qa_gold.jsonl
make eval-search LABEL=v3                    # 4. 평가 (결과 JSON은 data/eval/results/)
```

## Docker 실행

```bash
make docker-run                 # precheck-kb:real 빌드 후 호스트 DB로 실행 (make db-up + 적재 필요, DOCKER_PORT=8000)
# 오프라인 모드: docker build -t precheck-kb . && docker run --rm -p 8000:8000 -e KB_MODE=dummy precheck-kb
```

## curl 예시

예시 질의: "제휴 카드사와 공동 경품 이벤트, 응모자 정보를 카드사에 넘겨도 되나". 아래 chunk_id·job_id(`PIPA:17:1@v2023-09-15`, `PREC:2016do13263:s2`, `job_sample_failed` 등)는 오프라인 모드 예시 데이터 기준이다. 실제 모드에서는 /search 결과의 chunk_id를 쓴다(예: `PIPA:26:5@v2026-09-11`).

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
