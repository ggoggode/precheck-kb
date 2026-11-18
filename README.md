# precheck-kb

개인정보 법령·안내서·사례 지식베이스(KB)에서 근거를 찾고(`/search`) 처리 유형·분기를 판정하는(`/classify`) FastAPI 서비스. PreCheck 1번 파트.

## 전체 서비스에서 1번 파트의 위치

PreCheck는 B2C 커머스·멤버십 플랫폼의 담당자가 "이 개인정보 처리를 해도 되나"를 미리 점검하는 도우미다. 세 파트로 나뉜다. **2번**(precheck-session)이 사용자 질문에서 슬롯(상대·목적·보관 위치 등)을 뽑고 빈 슬롯을 되묻고 근거에 구속력·시점 라벨을 붙인다. **1번**(이 저장소)은 공개 법령·안내서·판례 KB에서 근거를 찾고, 그 근거로 처리 유형(제공·위탁·국외 이전·광고 등)·위험 요인·법적 요구사항·슬롯 분기를 판정한다. **3번**(precheck-action)이 1번 판정과 사내 현황(위탁 계약·동의·공개)을 대조해 가능/불가와 조치를 낸다. 1번은 가능/불가를 말하지 않고, KB에 사내 문서는 없다.

```
사용자 질문 → [2번] 슬롯 추출·되묻기 → [1번] POST /search (query + slots)
           → [2번] 라벨링(is_valid 등) → [1번] POST /classify (query + slots + 근거 id)
           → [2번/3번] 분기 슬롯 되묻기 → [3번] 사내 규정 대조 → 최종 판정·조치
```

## 준비물

| 준비물 | 경로 A 오프라인 | 경로 B 덤프 복원 | 경로 C 처음부터 구축 |
|---|---|---|---|
| Python 3.12 이상 (`python3.12` 또는 `python3.13`) | 필요 | 필요 | 필요 |
| Docker Desktop (compose v2) | 불필요 | 필요 | 필요 |
| 팀원이 전달한 DB 덤프 파일 `precheck_kb_<날짜>T<시분>.dump` | 불필요 | 필요 | 불필요 |
| OpenAI API 키 (`/search` 질의 임베딩 1회당 유료, 소액) | 불필요 | 필요 | 필요 (적재 임베딩 1,219건 포함) |
| 국가법령정보 Open API OC 키 + 호출 IP 등록 | 불필요 | 불필요 | 필요 |
| 안내서 PDF 3개 (아래 "데이터 출처") | 불필요 | 불필요 | 필요 |

**팀원 기본 경로는 B**다. A는 DB·키 없이 계약(응답 모양)만 확인할 때 쓴다(모든 `text`가 `[DUMMY]`로 시작하는 가짜 데이터). C는 KB를 직접 다시 만들 때만.

## 실행 경로 A — 오프라인 모드

```bash
git clone <이 저장소> precheck-kb && cd precheck-kb
python3 --version                             # 3.12 이상이면 python3, 아니면 설치된 python3.12 / python3.13 이름을 쓴다
python3.13 -m venv .venv                      # 예: Homebrew python@3.13. `command not found`면 "자주 막히는 곳"
.venv/bin/pip install -r requirements-dev.txt
```
예상 결과: 오류 없이 끝남(`pip` 새 버전 안내는 무시). 확인: `.venv/bin/python --version` → `Python 3.13.x`(또는 3.12.x). `.env`는 필요 없다.

```bash
make test
```
예상 결과: `342 passed, 73 deselected in ...s` (DB 테스트 73개는 건너뜀).

```bash
KB_MODE=dummy .venv/bin/uvicorn kb.main:app --port 8000
```
예상 결과: 로그에 `startup kb_mode=dummy repository=FixtureRepository classifier=FixtureClassifier jobs=InMemoryJobService`, 그리고 `Uvicorn running on http://127.0.0.1:8000`. 브라우저로 <http://localhost:8000/docs>. 확인 방법은 아래 "동작 확인".

## 실행 경로 B — DB 덤프 복원 (팀원 기본 경로)

```bash
git clone <이 저장소> precheck-kb && cd precheck-kb
python3.13 -m venv .venv                      # 3.12 이상 아무 인터프리터 (경로 A 참고)
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env
```
`.env`에서 다음을 채운다(표는 아래 ".env 항목"). 나머지는 그대로 둔다.
- `KB_MODE=real`
- `POSTGRES_PASSWORD=<아무 로컬 비밀번호>`
- `DATABASE_URL=postgresql://precheck:<같은 비밀번호>@localhost:5432/precheck`
- `OPENAI_API_KEY=<내 키>` (`/search`가 질의를 임베딩할 때 쓴다)

```bash
make db-up
```
예상 결과: `Container precheck-kb-db-1  Healthy`(컨테이너 이름 앞부분은 디렉터리 이름 = compose 프로젝트 이름). 처음에는 이미지(pgvector/pgvector:0.8.7-pg16)를 받느라 1~2분 걸린다. 5432가 이미 쓰이고 있거나 같은 이름의 클론이 둘이면 "자주 막히는 곳".

```bash
mkdir -p data/dump && cp <받은 파일>/precheck_kb_2026-11-14T2136.dump data/dump/
make db-restore DUMP=data/dump/precheck_kb_2026-11-14T2136.dump CONFIRM=1
```
`db-restore`는 먼저 마이그레이션을 적용하고(`applied 001_init.sql …` 4줄, 두 번째부터는 `up to date`), **어느 데이터베이스(컨테이너·compose 프로젝트)에 복원하는지 출력한 뒤** `CONFIRM=1`이 없으면 `refusing without CONFIRM=1`로 멈춘다. `--clean`으로 그 DB의 `kb` 테이블을 지우고 다시 만들기 때문이다. `DUMP`가 없거나 파일이 없으면 실행하지 않는다. 출력된 대상이 내 컨테이너인지 확인하고 `CONFIRM=1`을 붙인다. 예상 결과(마지막 표):

```
       document_id       | source_type | chunks
-------------------------+-------------+--------
 GUIDE_UNIFIED@v2025-07  | guide       |    324
 NETWORK_ACT@v2026-10-02 | law         |      9
 PIPA_DECREE@v2026-11-10 | decree      |    151
 PIPA@v2026-09-11        | law         |    236
 PREC:2016do13263        | precedent   |     24
 QA@v2025-12             | qa          |     99
 SPAM_GUIDE@v2025-12     | guide       |    150
```
합계 1,219개 청크(`/search`가 돌려줄 수 있는 현행 975 + 개인정보 보호법 직전 판 superseded 224 + 삭제 조문 repealed 20; 처음 적재는 삭제 조문 18개를 포함한 993행). 덤프에는 안내서 원문이 들어 있다(**무단전재 금지** 자료). 팀 안에서만 직접 전달하고 어디에도 커밋·업로드하지 않는다(`data/dump/`는 gitignore).

```bash
make run
```
예상 결과: `startup kb_mode=real repository=PgRepository classifier=FixtureClassifier`. 판정까지 실제로 하려면 "판정 켜기".

## 실행 경로 C — 처음부터 구축

경로 B의 venv·`.env`까지 한 뒤(`LAW_OC`도 채운다), 덤프 복원 대신:

```bash
make db-up
make migrate                 # db/migrations/*.sql 적용. 예상: 4개 적용 로그, 재실행하면 아무것도 안 함
# 안내서 PDF 3개를 받아 이 이름으로 둔다 (커밋 금지):
#   data/raw/GUIDE_UNIFIED/v2025-07.pdf  data/raw/SPAM_GUIDE/v2025-12.pdf  data/raw/QA/v2025-12.pdf
make ingest-sample           # fetch(법령 API) → parse → chunk → load(+임베딩 1,219건, 유료 소액)
make run
```
fetch가 `law API rejected the request`로 멈추면 OC 키의 호출 IP 등록이 안 된 것이다("자주 막히는 곳"). 단계별 실행: `.venv/bin/python -m ingest {fetch|parse|chunk|load|all} [--doc CODE] [--sample] [--reembed]`, 재청킹·재임베딩은 `make reindex`. **`python -m ingest`는 `.env`를 읽지 않는다**(`LAW_OC is not set` / `DATABASE_URL is not set`로 멈춤): `make` 타깃을 쓰거나, 먼저 `set -a; . ./.env; set +a`로 셸에 올린 뒤 실행한다.

## .env 항목

`.env`는 gitignore다. 서버는 시작할 때 `.env`를 읽되 이미 export된 셸 변수가 우선한다(`override=False`). `make test`는 `.env`를 읽지 않는다(아래).

| 변수 | 뜻 | 필요한 경로 | 예시 |
|---|---|---|---|
| `KB_MODE` | `real` = Postgres+pgvector, `dummy` = 오프라인 고정 데이터. 미지정 = dummy | B·C: `real` | `real` |
| `POSTGRES_USER` | db 컨테이너가 처음 뜰 때 만드는 사용자 | B·C | `precheck` |
| `POSTGRES_PASSWORD` | 그 사용자 비밀번호(로컬 전용) | B·C | `change-me` |
| `POSTGRES_DB` | 만들 데이터베이스 이름 | B·C | `precheck` |
| `POSTGRES_PORT` | db 컨테이너를 호스트에 노출할 포트(미지정 5432). 바꾸면 `DATABASE_URL`도 같은 포트로 | 5432 충돌 때 | `5433` |
| `DATABASE_URL` | 호스트에서 쓰는 접속 문자열(migrate·ingest·서버) | B·C | `postgresql://precheck:change-me@localhost:5432/precheck` |
| `TEST_DATABASE_URL` | `make test-db`용. 미지정이면 `DATABASE_URL`의 db 이름에 `_test` | 선택 | `postgresql://precheck:change-me@localhost:5432/precheck_test` |
| `LAW_OC` | 국가법령정보 Open API OC 값(ingest fetch) | C | `your-law-oc-id` |
| `OPENAI_API_KEY` | 임베딩(`/search` 질의, 적재)과 `CLASSIFIER_MODE=llm` 판정 | B·C | `sk-...` |
| `CLASSIFIER_MODE` | `llm` = 실제 판정, 미지정/`dummy` = 고정 예시 응답 | 판정 켤 때 | `llm` |
| `CLASSIFY_MODEL` | 판정 모델(기본값 없음, `llm`이면 필수) | 판정 켤 때 | `gpt-4.1-mini` |
| `CLASSIFY_VERSION` | 판정 계열 `v2`(판정표, 기본) 또는 `v1.1` | 선택 | `v2` |
| `EMBED_MODEL` / `EMBED_DIM` | 임베딩 모델·차원. 덤프와 같아야 한다(`text-embedding-3-small`, 1536) | B·C | `text-embedding-3-small` / `1536` |
| `KB_SEARCH_*` | 검색 플래그. 비워 두면 검색 v3.1 기본값. 실험용 | 건드리지 않음 | (주석) |
| `APP_PORT` | `docker compose up app`에서 앱을 노출할 호스트 포트(미지정 8000) | compose로 앱 띄울 때 | `8001` |

## 판정 켜기 (`/classify`를 실제 LLM 판정으로)

`.env`에 세 줄:
```
CLASSIFIER_MODE=llm
CLASSIFY_MODEL=gpt-4.1-mini
OPENAI_API_KEY=sk-...
```
`make run`을 다시 하면 시작 로그가 `classifier=LLMClassifierV2`로 바뀐다. 둘 중 하나가 없으면 시작 시 `CLASSIFIER_MODE=llm needs CLASSIFY_MODEL` 같은 오류로 멈춘다.

- 비용: 판정 1회 = OpenAI chat 호출 1회. gpt-4.1-mini, 근거 17개(top_k 3)면 호출당 약 $0.003, 근거 27개(top_k 5)면 약 $0.006(`docs/human/experiments.md`의 21회 묶음 비용에서 나눈 값).
- 지연: 평소 3~4초. 타임아웃 90초, 전송 오류·429·5xx는 서버가 3회 재시도(1·2·4초 대기) 뒤 502 `HTTP_ERROR`. 호출 쪽 타임아웃은 120초 이상.
- `CLASSIFIER_MODE`를 지정하지 않으면 `/classify`는 **고정 예시 응답**이다. 입력 근거에 없는 인용을 지우는 검증은 이때도 적용되므로, 실제 KB의 chunk_id를 넣으면 예시의 인용이 지워진 쟁점이 `insufficient`(`citation_not_in_evidence`)로 밀려난다. 응답 모양을 볼 때만 쓴다.

## 동작 확인

서버가 떠 있는 상태에서(`PORT`를 바꿨으면 주소도 바꾼다). 요청 본문은 공유 fixture의 `request`를 그대로 쓴다.

```bash
curl -s localhost:8000/health
```
예상: `{"status":"ok"}`

```bash
python3 -c 'import json; print(json.dumps(json.load(open("tests/fixtures/shared/card_co_unknown.search.json"))["request"]))' \
  | curl -s -X POST localhost:8000/search -H 'content-type: application/json' -d @- \
  | python3 -c 'import json,sys; r=json.load(sys.stdin); print(r["query_tags"], len(r["evidences"])); [print(e["chunk_id"], e["source_type"], e["text"][:30]) for e in r["evidences"][:3]]'
```
예상(경로 B·C, 실제 KB): `['ad_message', 'provide', 'entrust'] 17`, 첫 줄 `NETWORK_ACT:50@v2026-10-02 law 제50조(영리목적의 광고성 정보 전송 제한)…`, 이어서 `PIPA:26:1@v2026-09-11`, `PIPA:18:5@v2026-09-11`. 순서는 검색 순위이고 `score`(코사인) 순이 아니다. 전체 응답 예시는 `tests/fixtures/shared/card_co_unknown.search.json`의 `response`.
예상(경로 A): `['collect_use', 'provide', 'entrust', 'ad_message'] 7`, 첫 줄 `PIPA:17:1@v2023-09-15 law [DUMMY] 개인정보처리자는 …` — 예시 데이터라 chunk_id 날짜가 옛것이고 `text`가 `[DUMMY]`로 시작한다.

```bash
python3 -c 'import json; print(json.dumps(json.load(open("tests/fixtures/shared/card_co_unknown.classify.json"))["request"]))' \
  | curl -s -X POST localhost:8000/classify -H 'content-type: application/json' -d @- \
  | python3 -c 'import json,sys; r=json.load(sys.stdin); print(r["status"]); [print(i["type"], i["decided_by"], [b["if"] for b in i["branches"]]) for i in r["issues"]]; print(r["insufficient"])'
```
예상(`CLASSIFIER_MODE=llm`, 실제 KB): `ok`, 쟁점 세 개 — `collect_use llm []`, `None rule [{'counterparty_use': 'own_use'}, {'counterparty_use': 'delegated_only'}]`(제공/위탁이 미정 슬롯으로 분기), `ad_message llm []`. 모델 판단(`llm`) 부분은 재호출 시 문구가 달라질 수 있다. 전체 응답 예시는 `card_co_unknown.classify.json`의 `response`.
예상(`CLASSIFIER_MODE` 미지정, 경로 A·B 공통): `ok`, 쟁점 하나 `None llm [{'counterparty_use': 'delegated_only'}, {'counterparty_use': 'own_use'}]`, 그리고 `insufficient`에 `collect_use`·`ad_message`가 `citation_not_in_evidence`로 두 건. 고정 예시 응답의 인용이 입력 근거 id와 맞지 않아 그 쟁점들이 밀려난 것이며 정상이다(위 "판정 켜기").

에러는 전부 `{"error":{"code","message","request_id"}}` 한 형태다: 400 `INVALID_INPUT`(입력 오류, 422 없음), 404 `NOT_FOUND`, 502 `HTTP_ERROR`(LLM 실패). 모든 응답에 `request_id`가 있고 요청의 `request_id`를 그대로 돌려준다.

## 포트

- 기본 8000. 바꾸기: `make run PORT=8001` 또는 `uvicorn kb.main:app --port 8001`.
- 세 파트를 한 PC에서 띄울 때 제안: **1번 8000, 2번 8001, 3번 8002**(2·3번 기본값도 8000이다).
- Postgres 호스트 포트는 `.env`의 `POSTGRES_PORT`(기본 5432). 바꾸면 `DATABASE_URL`의 포트도 같이 바꾼다.
- `docker compose up app`으로 앱을 띄울 때는 `APP_PORT`.

## 자주 막히는 곳

| 증상 | 원인·조치 |
|---|---|
| `make db-up`이 `port is already allocated` | 5432를 다른 Postgres가 쓰고 있다. `.env`에 `POSTGRES_PORT=5433`, `DATABASE_URL`의 포트도 5433으로 바꾸고 다시 `make db-up` |
| 같은 PC에 이 저장소를 두 번 클론해서 둘 다 띄우려 함 | compose 프로젝트 이름 = 디렉터리 이름이라 이름이 같으면 **같은 컨테이너를 덮어쓴다**. 두 번째 클론의 `.env`에 `COMPOSE_PROJECT_NAME=precheck-kb-2`와 `POSTGRES_PORT=5433`(+ `DATABASE_URL` 포트)을 넣는다. 그러면 컨테이너·볼륨이 따로 생긴다 |
| `make migrate`·`make run`에서 `connection refused` / `password authentication failed` | db 컨테이너가 안 떠 있거나(`docker compose ps`), `DATABASE_URL`의 비밀번호·포트가 `POSTGRES_PASSWORD`·`POSTGRES_PORT`와 다르다. 비밀번호를 바꿨으면 볼륨에 옛 비밀번호가 남아 있으니 `docker compose down -v`(이 프로젝트 DB 데이터 삭제) 뒤 다시 |
| 응답 `text`가 `[DUMMY]`로 시작, chunk_id가 `PIPA:17:1@v2023-09-15` 같은 옛 날짜 | 오프라인 모드로 떠 있다. `.env`의 `KB_MODE=real`을 확인하고, 셸에 `KB_MODE=dummy`가 export돼 있지 않은지(`echo $KB_MODE`) 확인. 시작 로그의 `kb_mode=`가 기준 |
| `/search`가 502 또는 시작 시 `KB_MODE=real needs ...` | 임베딩 키(`OPENAI_API_KEY`)가 없거나 틀렸다. 셸에 export된 옛 키가 `.env`보다 우선한다(`unset OPENAI_API_KEY`) |
| `make ingest-sample`이 `law API rejected the request` | `LAW_OC`가 없거나 Open API에 등록한 호출 IP가 지금 IP와 다르다(국가법령정보 공동활용은 IP 등록제). 경로 B에서는 fetch가 필요 없다 |
| `POST /kb/laws/sync`의 job이 `status=failed, stage=fetch` | **예상된 동작**: 이 서버의 IP가 Open API에 등록돼 있지 않거나(`law API rejected the request`), `LAW_OC`가 없거나, 법령 API가 점검 중(`302 Found` → 점검 페이지. 2026-11-14 확인: 11/13 21:00~11/14 21:00 점검)이다. KB는 바뀌지 않았고, IP 등록 뒤 다시 POST하면 된다. error에는 URL·키가 들어가지 않는다 |
| `make db-restore`가 바로 멈춤 | `DUMP=` 경로가 없거나 파일이 없거나 `CONFIRM=1`이 없다. 출력된 대상 DB를 확인하고 다시 |
| `make db-restore`에서 `type "vector" does not exist` | 마이그레이션이 안 돌았다(`db-restore`가 먼저 돌리지만 `DATABASE_URL`이 틀리면 건너뛴다). `make migrate`가 성공하는지 먼저 |
| `make test`가 `.env`(KB_MODE=real 등)에 영향을 받지 않는 이유 | Makefile이 테스트 타깃에서 `KB_MODE`·`DATABASE_URL`·`CLASSIFIER_MODE`·`KB_SEARCH_*`를 지우고(`TEST_UNSET`), 서버는 `.env`를 import 시점이 아니라 시작(lifespan)에서만 읽는다. 그래서 테스트는 항상 오프라인 모드로 돈다. DB 테스트는 `make test-db`(`_test` DB에 fixture 적재) |
| `python3.13: command not found` (또는 3.12) | `python3 --version`이 3.12 이상이면 `python3 -m venv .venv`, 아니면 3.12+를 설치한다(macOS: `brew install python@3.13`). venv를 만든 뒤에는 `.venv/bin/...`만 쓰므로 이름은 상관없다 |

## 연동 — 반드시 읽을 문서

- **[INTEGRATION.md](INTEGRATION.md)**: 연동 규칙(chunk_id 형식, `type: null` + `branches` 해석, `insufficient` 뜻, `is_valid` 규칙, 재시도·타임아웃)과 2번·3번 체크리스트, 각 파트 세션에 붙여 넣을 프롬프트.
- **[integration/proposals/mapping.md](integration/proposals/mapping.md)**: 2번 슬롯·1번 결과를 3번 입력으로 바꾸는 용어 대응표와 팀 결정 항목 6개. **합의 전 제안**이다.
- **`openapi.json`**: 서버 없이 읽는 계약 스냅샷(`make openapi`로 갱신, 오래되면 `make test`가 실패). 모델은 `schemas/`(`from schemas import Evidence, ClassifyResult`).
- **`tests/fixtures/shared/`**: 시나리오 4개 × `/search`·`/classify`의 실제 요청·응답 짝(검색 v3.1, classify-v2.6). 서버 없이 `response`를 mock으로 쓴다.

## 엔드포인트 (10개)

| | 설명 |
|---|---|
| `POST /search` | 근거 검색. `current`·`pending`만, source_type별 `top_k_per_source`개(법령·시행령은 조당 1개), 검색 순위 순(벡터 + 인용 확장 RRF; 동점 법령 > 시행령 > 고시 > 안내서 > 질의응답 > 사례), 그 뒤 `slots`가 가리키는 처리 유형의 핵심 조(`data/tags/core.yaml`) 보장. `score`는 코사인이라 순서와 다를 수 있음 |
| `POST /classify` | 처리 유형·위험 요인·법적 요구사항·분기 판정(가능/불가는 3번). 입력에 없는 인용과 `is_valid=false` 근거 제거, `evidence_strength` 재계산. `CLASSIFIER_MODE=llm`이면 LLM 판정, 아니면 고정 예시 |
| `GET /kb/chunks/{chunk_id}` | 청크 원문(모든 status, `score=null`) |
| `GET /kb/chunks/{chunk_id}/related` | **[provisional]** 위임 조문·안내서 절·사례(법령·시행령 청크만 내용 있음) |
| `GET /kb/articles/{article_key}/history` | **[provisional]** 조 단위 개정 이력(항 키는 조로 자름). 지금은 법령 판이 하나라 1건 |
| `GET /kb/documents` | 문서 목록(`?source_type=`) |
| `POST /kb/documents` | 문서 업로드 → 202 job. **고정 예시 응답**(적재 안 됨) |
| `POST /kb/laws/sync` | 법령 동기화 → 202 job. **실제**(`KB_MODE=real`): fetch(법령 API) → parse → chunk → embed를 서버 안 스레드가 돌리고 `kb.ingest_jobs`에 기록. body 생략 = PIPA·PIPA_DECREE·NETWORK_ACT, 모르는 코드 400. 한 번에 하나만(진행 중이면 그 job_id 반환). 같은 판이면 `changed_articles=[]`·임베딩 0. 실패하면 KB는 그대로 |
| `GET /kb/jobs/{job_id}` | job 상태(`stage`는 running·failed만: fetch|parse|chunk|embed, `chunk_count`는 upsert한 청크 수, `changed_articles`는 해시가 달라진 조 키). 서버가 재시작되면 진행 중이던 job은 failed로 남는다 |
| `GET /health` | `{"status":"ok"}` |

[provisional]은 법령 API 확인 뒤 형식이 바뀔 수 있다.

## 평가 실행 (기본 오프라인)

유료 호출은 `ONLINE=1`을 붙일 때만 일어난다. 붙이지 않으면 캐시에 없는 질의·판정에서 실패한다(비용 사고 방지).

```bash
make eval-search LABEL=v3           # 검색 평가: data/eval/qa_gold.jsonl(QA 99문항 + smoke) → Recall@5/Hit@5/MRR. 결과 data/eval/results/, 행은 docs/human/experiments.md
make eval-classify                  # 판정 평가: data/eval/classify_gold.jsonl(개발 7문항)
make eval-e2e E2E_ARGS="--runs 3"   # 질의+슬롯 → /search → 라벨 흉내 → /classify
make fixtures ONLINE=1              # 공유 fixture 재생성(임베딩 4회 + 판정 4회 유료). 판정 프롬프트·검색 기본값이 바뀌었을 때만
make openapi                        # openapi.json 스냅샷 갱신
make test-db                        # _test DB에 fixture 적재 후 계약 테스트를 실제 저장소로(db-up 필요)
```
`data/eval/qa_gold.jsonl`은 QA PDF 원문을 인용하므로 커밋하지 않는다. PDF를 받은 뒤 `.venv/bin/python scripts/build_qa_gold.py`로 만든다(정답 키는 커밋된 `data/eval/qa_gold_keys.jsonl`).

## DB 덤프 만들기 (팀원에게 전달)

```bash
make db-dump      # → data/dump/precheck_kb_<오늘>T<시분>.dump (pg_dump custom, kb 스키마만, 약 6 MB; 같은 날 여러 번 떠도 덮어쓰지 않음)
```
덤프·복원은 db 컨테이너 안의 pg_dump/pg_restore를 쓰므로 호스트에 Postgres 도구가 없어도 된다. 덤프에는 안내서 원문(무단전재 금지)이 들어 있다. **메신저·드라이브로 팀 안에서만 직접 전달하고 커밋·공개 업로드하지 않는다.** 받은 쪽은 경로 B의 `make db-restore DUMP=... CONFIRM=1`.

## Docker로 앱 실행

```bash
make docker-run                 # precheck-kb:real 이미지 빌드 후 호스트 DB로 실행 (db-up + 적재/복원 필요, DOCKER_PORT=8000)
# 오프라인 모드만: docker build -t precheck-kb . && docker run --rm -p 8000:8000 -e KB_MODE=dummy precheck-kb
```
이미지에는 `kb/`·`schemas/`·`requirements.txt`와, 실제 법령 동기화를 위해 `ingest/`·`db/`·`data/sources.yaml`·`data/tags/`·`data/eval/exclude_ids.txt`가 들어간다(85 MB). `data/raw|parsed|chunks`는 이미지에 없고 compose가 `./data`를 볼륨으로 붙인다. `LAW_OC`는 `.env`에서 `env_file`로 들어간다.

**알려진 한계(의도된 것)**
- 서버는 **uvicorn worker 1개**로 돈다(`make run`이 `--workers 1`로 고정, Dockerfile CMD도 1개). 법령 동기화가 서버 프로세스 안의 스레드에서 돌기 때문이다. 여러 worker로 띄우면 동시 실행 보호(DB 유니크 인덱스)는 유지되지만 재시작 정리(reaper)가 다른 worker의 job을 failed로 바꿀 수 있다.
- `POST /kb/laws/sync`에는 **인증이 없다**. 사내 네트워크 안에서만 노출한다는 전제다.

## 데이터 출처

`data/sources.yaml`(manifest) 기준. 키·OC 값은 `.env`에만.

### 자동 수집 (국가법령정보 Open API)

필요한 것: `.env`의 `LAW_OC`(open.law.go.kr 공동활용 신청으로 받은 OC)와 호출 IP 등록. `make ingest-sample`의 fetch 단계가 받는다.

| 자료명 | target | 수집 기준 | 비고 |
|---|---|---|---|
| 개인정보 보호법 | `law` (+ `eflaw`) | 현행 + 직전 판 1개(`acquisition.history_versions: 1`, 시행일 기준 연혁, `python -m ingest fetch` 전용), 시행일자로 저장 | 적재됨(2026-09-11 현행, 2025-10-02 superseded) |
| 개인정보 보호법 시행령 | `law` | 현행, 시행일자로 저장 | 적재됨 |
| 정보통신망 이용촉진 및 정보보호 등에 관한 법률 | `law` | 현행, 시행일자로 저장 | 적재됨, 일부 조만(`acquisition.select`) |
| 정보통신망법 시행령 (광고성 정보 관련 조문) | `law` | 현행, 제61·62·62조의2·62조의3만(`acquisition.select.articles`) | 시나리오 세트(4청크) |
| 표준 개인정보 보호지침 | `admrul` | 현행 고시, 시행일자로 저장. 별표는 적재하지 않음 | 시나리오 세트(80청크) |
| 개인정보 국외 이전 운영 등에 관한 규정 | `admrul` | 현행 고시 | 시나리오 세트(28청크) |
| 개인정보 처리 방법에 관한 고시 | `admrul` | 현행 고시 | 시나리오 세트(5청크) |
| 개인정보의 안전성 확보조치 기준 | `admrul` | 현행 고시 | 시나리오 세트(28청크) |
| 개인정보보호위원회 결정문 3건 (제2026-011-075호, 제2026-002-004호, 제2025-207-166호) | `ppc` | 결정문일련번호 고정(`acquisition.id`), 의결일로 저장 | 시나리오 세트(58청크) |
| 대법원 2016도13263 (경품 행사 응모 정보의 제3자 제공) | `prec` | 사건번호 일치, 선고일자 | 적재됨 |

**시나리오 세트**(manifest `scenario: true`, 203청크)는 3번 파트 시장조사(재위탁·광고성 정보·제3자 제공·국외 이전) 기준으로 추가한 자료다. `make ingest-sample`에는 들어가지 않고 **`make ingest-scenario`**로만 적재한다(`STAGE=chunk`를 붙이면 DB 적재 전까지만). 이 세트를 적재하면 `/search` 결과에 `notice`·`decision` 근거가 추가되므로 README "동작 확인"의 예상 출력과 달라진다. 결정문을 더 넣으려면 `scripts/find_decisions.py <키워드>`로 결정문일련번호를 찾아 manifest에 `PIPC_DEC` 항목을 추가한다.

### 직접 다운로드

사람이 받아 `save_path` 이름으로 저장한다(fetch는 파일이 있는지만 확인). 적재됨 = `in_sample: true`.

| 자료명 | 발행기관 | 판/버전 | 다운로드 위치 | 저장 경로 | 비고 |
|---|---|---|---|---|---|
| 개인정보 처리 통합 안내서 | 개인정보보호위원회 | v2025-07 | <https://pipc.go.kr/np/cop/bbs/selectBoardArticle.do?bbsId=BS217&mCode=D010030000&nttId=11352#LINK> | `data/raw/GUIDE_UNIFIED/v2025-07.pdf` | 적재됨; 무단전재 금지, 가공·인용 시 출처 표시 |
| 불법스팸 방지를 위한 정보통신망법 안내서 | 한국인터넷진흥원(KISA) | v2025-12 | <https://www.kisa.or.kr/2060301/form?postSeq=19> | `data/raw/SPAM_GUIDE/v2025-12.pdf` | 적재됨; 출처 표시 확인 필요 |
| 개인정보 처리방침 작성지침 | 개인정보보호위원회 | v2025-04 | <https://www.privacy.go.kr/front/search/search.do?searchTab=FILE&displaySize=10&page=1&andSearch=N&parSearch=&searchTerm=%EA%B0%9C%EC%9D%B8%EC%A0%95%EB%B3%B4%20%EC%B2%98%EB%A6%AC%EB%B0%A9%EC%B9%A8%20%EC%9E%91%EC%84%B1%EC%A7%80%EC%B9%A8> | `data/raw/POLICY_GUIDE/v2025-04.pdf` | 미적재 |
| 개인정보 처리 위·수탁 안내서 (구판) | 개인정보보호위원회 | v2020-12 | <https://pipc.go.kr/np/cop/bbs/selectBoardArticle.do?bbsId=BS217&mCode=D010030000&nttId=7040> | `data/raw/GUIDE_ENTRUST/v2020-12.pdf` | 미적재; kb_status=superseded |
| 개인정보 질의응답 모음집 | 개인정보보호위원회(개인정보 포털) | v2025-12 | <https://www.privacy.go.kr/front/search/search.do?searchTab=FILE&displaySize=10&page=1&andSearch=N&parSearch=&searchTerm=%EA%B0%9C%EC%9D%B8%EC%A0%95%EB%B3%B4%20%EC%A7%88%EC%9D%98> | `data/raw/QA/v2025-12.pdf` | 적재됨; 무단전재 금지, 가공·인용 시 출처 표시 |
| 개인정보위 결정문 - 마케팅 동의 필수 설정·포괄 동의 처분 | 개인정보보호위원회 | 미정 | <https://www.pipc.go.kr/np/default/agenda.do?mCode=E030010000> | `data/raw/DEC/{의안번호}.pdf` | 미적재 |
| 개인정보위 결정문 - 다른 목적으로 받은 정보의 마케팅 이용 처분 | 개인정보보호위원회 | 미정 | <https://www.pipc.go.kr/np/default/agenda.do?mCode=E030010000> | `data/raw/DEC/{의안번호}.pdf` | 미적재 |
| 개인정보 분쟁조정 사례 (공공데이터) | 공공데이터포털 | 미정 | <https://www.data.go.kr/biz/dcat/metadata/15149462.do> | `data/raw/DISPUTE/latest.csv` | 미적재 |

## 커밋하지 않는 것

- `.env`(키), `data/dump/`(덤프: 안내서 원문 포함), `data/raw/`(법령 API 응답·PDF), `data/parsed/`, `data/chunks/`, `data/eval/results/`, `data/eval/qa_gold.jsonl`(QA 원문 인용). 모두 gitignore.
- 다시 만드는 법: PDF를 저장 경로에 두고 `make ingest-sample`(경로 C), 평가셋은 `scripts/build_qa_gold.py`.
