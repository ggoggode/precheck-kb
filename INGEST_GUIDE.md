# 법령 데이터 수집·적재 가이드 (팀원용 요약)

실제 시나리오 테스트를 위해 각자 PC에서 KB를 **처음부터 구축**하는 절차다. DB 덤프는 전달하지 않는다.
자세한 설명과 전체 옵션은 [README.md](README.md)의 "실행 경로 C", ".env 항목", "데이터 출처"에 있다.

## 1. 준비물

| 항목 | 설명 |
|---|---|
| Python 3.12 이상 | venv 생성용 |
| Docker Desktop (compose v2) | Postgres + pgvector 컨테이너 |
| OpenAI API 키 | 적재 임베딩 1,219건 + `/search` 질의 임베딩 (유료, 소액) |
| 국가법령정보 Open API OC 값 | [open.law.go.kr](https://open.law.go.kr) 공동활용 신청으로 발급. **호출 IP 등록 필수** (IP 등록제) |
| 안내서 PDF 3개 | 직접 다운로드 (아래 3번) |

## 2. 설치와 `.env`

```bash
git clone <이 저장소> precheck-kb && cd precheck-kb
python3.13 -m venv .venv                      # 3.12 이상이면 무엇이든
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env
```

`.env`에서 아래만 채우고 나머지는 그대로 둔다.

```
KB_MODE=real
POSTGRES_PASSWORD=<아무 로컬 비밀번호>
DATABASE_URL=postgresql://precheck:<같은 비밀번호>@localhost:5432/precheck
OPENAI_API_KEY=<내 키>
LAW_OC=<내 OC 값>
```

## 3. 안내서 PDF 내려받기

법령·판례는 API로 자동 수집되지만 안내서는 사람이 받아야 한다. 아래 **경로와 파일명 그대로** 저장한다.

| 자료 | 저장 경로 | 받는 곳 |
|---|---|---|
| 개인정보 처리 통합 안내서 (2025-07) | `data/raw/GUIDE_UNIFIED/v2025-07.pdf` | [개인정보보호위원회](https://pipc.go.kr/np/cop/bbs/selectBoardArticle.do?bbsId=BS217&mCode=D010030000&nttId=11352#LINK) |
| 불법스팸 방지를 위한 정보통신망법 안내서 (2025-12) | `data/raw/SPAM_GUIDE/v2025-12.pdf` | [KISA](https://www.kisa.or.kr/2060301/form?postSeq=19) |
| 개인정보 질의응답 모음집 (2025-12) | `data/raw/QA/v2025-12.pdf` | [개인정보 포털](https://www.privacy.go.kr/front/search/search.do?searchTab=FILE&displaySize=10&page=1&andSearch=N&parSearch=&searchTerm=%EA%B0%9C%EC%9D%B8%EC%A0%95%EB%B3%B4%20%EC%A7%88%EC%9D%98) |

안내서는 무단전재 금지 자료다. `data/raw/`는 gitignore이며 커밋·공개 업로드하지 않는다.

## 4. 수집·적재 실행

```bash
make db-up            # Postgres + pgvector 시작 (처음엔 이미지 받느라 1~2분)
make migrate          # 테이블 생성 (마이그레이션 5개)
make ingest-sample    # 수집 → 파싱 → 청킹 → 임베딩·적재
make run              # 서버 시작 → http://localhost:8000/docs
```

`make ingest-sample`이 하는 일:

| 단계 | 내용 |
|---|---|
| fetch | 국가법령정보 Open API에서 개인정보 보호법·시행령·정보통신망법·판례를 받는다. PDF는 파일이 있는지만 확인한다 |
| parse | 조·항 단위로 구조화한다 |
| chunk | 검색 단위(청크)로 나눈다 |
| load | OpenAI 임베딩을 만들어 Postgres에 넣는다 (1,219개 청크, 그중 `/search`가 돌려주는 현행 청크 975개) |

## 5. 확인

```bash
curl -s localhost:8000/health        # {"status":"ok"}
```

`/search` 응답의 `text`가 `[DUMMY]`로 시작하면 오프라인 모드로 떠 있는 것이다. `.env`의 `KB_MODE=real`을 확인한다.

`/classify`까지 실제 LLM 판정으로 테스트하려면 `.env`에 두 줄을 추가하고 `make run`을 다시 한다.

```
CLASSIFIER_MODE=llm
CLASSIFY_MODEL=gpt-4.1-mini
```

## 6. 적재 이후 법령 갱신

서버가 떠 있는 상태에서 `POST /kb/laws/sync` → 응답의 job_id로 `GET /kb/jobs/{id}` 조회.
법령이 바뀌지 않았으면 `changed_articles=[]`로 끝나고 임베딩 비용이 들지 않는다. 이때도 `LAW_OC`와 IP 등록이 필요하다.

## 7. 자주 막히는 곳

| 증상 | 원인과 해결 |
|---|---|
| `law API rejected the request` | `LAW_OC`가 없거나, Open API에 등록한 IP와 지금 IP가 다르다. IP를 등록하고 다시 실행 |
| fetch에서 `302 Found` | 법령 API 점검 중이다. 점검이 끝난 뒤 다시 실행 |
| `LAW_OC is not set` / `DATABASE_URL is not set` | `python -m ingest`를 직접 실행했다. 이 명령은 `.env`를 읽지 않으므로 `make` 타깃을 쓴다 |
| `port is already allocated` | 5432를 다른 Postgres가 쓰고 있다. `.env`에 `POSTGRES_PORT=5433`을 넣고 `DATABASE_URL`의 포트도 5433으로 바꾼다 |
| `connection refused` / `password authentication failed` | db 컨테이너가 안 떠 있거나(`docker compose ps`), `DATABASE_URL`의 비밀번호·포트가 `.env`의 다른 값과 다르다 |
| `/search`가 502 | `OPENAI_API_KEY`가 없거나 틀렸다. 셸에 export된 옛 키가 `.env`보다 우선한다(`unset OPENAI_API_KEY`) |

그 밖의 경우는 README의 "자주 막히는 곳" 표를 본다.

## 8. 시나리오 세트 추가 적재 (선택)

재위탁·광고성 정보·제3자 제공·국외 이전 시나리오용 추가 자료다. 전부 법령 API로 자동 수집되고 PDF가 필요 없다.

```bash
make ingest-scenario              # 수집 → 파싱 → 청킹 → 임베딩·적재 (203개 청크, 유료 소액)
make ingest-scenario STAGE=chunk  # DB 적재 전까지만 (무료, 결과는 data/chunks/)
```

| 자료 | 청크 | 쓰임 |
|---|---|---|
| 정보통신망법 시행령 제61·62·62조의2·62조의3 | 4 | 광고 전송기준, 수신거부, 수신동의 2년 주기 확인 |
| 표준 개인정보 보호지침 | 80 | 동의 받는 방법, 수탁자 선정·감독, 처리방침 작성·공개 |
| 개인정보 국외 이전 운영 등에 관한 규정 | 28 | 국외 이전 인증·중지 명령 |
| 개인정보 처리 방법에 관한 고시 | 5 | 동의·법정대리인 동의 세부 기준 |
| 개인정보의 안전성 확보조치 기준 | 28 | 접근 권한·접속 기록 등 관리·감독 조치 근거 |
| 개인정보보호위원회 결정문 3건 | 58 | 전자상거래 유출(안전조치·국외 이전), 쇼핑몰 솔루션 수탁자, 광고대행 사업자 |

- 기본 적재(`make ingest-sample`) 뒤에 실행한다. 다시 실행하면 바뀐 청크만 임베딩한다.
- 적재하면 `/search` 응답에 `notice`(고시)·`decision`(결정문) 근거가 추가된다.
- 결정문을 더 넣으려면 `set -a; . ./.env; set +a; .venv/bin/python scripts/find_decisions.py <키워드>`로 결정문일련번호를 찾아 `data/sources.yaml`에 `PIPC_DEC` 항목을 추가한다.
