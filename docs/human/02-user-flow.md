# 02. 사용자 흐름

## 메인 흐름 (현업 질문 → 최종 답변)

1. 현업이 질문한다. 예: "제휴 카드사와 공동 경품 이벤트, 응모자 정보를 카드사에 넘겨도 되나"
2. 2번이 슬롯을 추출하고 필요하면 되묻는다.
3. 1번 `/search`가 근거를 검색한다.
4. 2번이 구속력·개정 경고 라벨을 붙인다.
5. 1번 `/classify`가 처리 유형을 판정한다.
6. 3번이 사내 현황과 대조한다.
7. 최종 답변과 회신문을 만든다.

```mermaid
sequenceDiagram
    actor U as 현업
    participant P2 as 2번 (슬롯·라벨)
    participant P1 as 1번 precheck-kb
    participant P3 as 3번 (판정·사내 조치)

    U->>P2: 질문
    P2-->>U: (필요 시) 조건 되묻기
    U->>P2: 답변
    P2->>P1: POST /search {query, slots, filters}
    P1-->>P2: {query_tags, evidences, request_id}
    P2->>P2: 구속력·개정 경고 라벨링
    P2->>P1: POST /classify {query, slots, evidences_with_labels}
    P1-->>P2: ClassifyResult + request_id
    P2->>P3: 판정 결과 + 라벨된 근거
    P3->>P3: 사내 현황 대조 → 가능/조건부/불가/판단 불가
    P3-->>U: 최종 답변·회신문
```

검색(3)과 판정(5) 사이에 2번 라벨링(4)이 들어가므로 두 엔드포인트를 나눴다([03](03-api-design.md) 참고).

`request_id`는 요청에 없으면 1번이 만든다. 구간별 응답 시간을 측정하는 데 쓴다. 요청마다 구간 시간을 JSON 로그 한 줄로 남긴다(응답 필드가 아니며 계약도 아니다). 나중에는 `kb.request_logs`에 저장한다.

## 검토자 흐름

검토자는 슬롯 없이 검색하고, 청크 원문을 본 뒤 개정 이력과 관련 근거를 따라간다.

```mermaid
sequenceDiagram
    actor R as 검토자
    participant P1 as 1번 precheck-kb

    R->>P1: POST /search {query}
    P1-->>R: {query_tags, evidences, request_id}
    R->>P1: GET /kb/chunks/{chunk_id}
    P1-->>R: Evidence (score=null)
    R->>P1: GET /kb/articles/{article_key}/history [provisional]
    P1-->>R: 버전 목록 (최신순)
    R->>P1: GET /kb/chunks/{chunk_id}/related [provisional]
    P1-->>R: {delegated, guide_sections, cases}
```

- `/search`는 `current`·`pending` 근거만 돌려준다. 대체(`superseded`)되거나 삭제(`repealed`)된 버전은 `/kb/chunks/{id}`와 history로만 볼 수 있다.

## 적재 흐름

법령 동기화와 문서 업로드는 비동기 job을 만들고, 결과는 job을 조회해서 확인한다.

```mermaid
sequenceDiagram
    actor A as 적재 호출자
    participant P1 as 1번 precheck-kb

    A->>P1: POST /kb/laws/sync {law_codes?} (생략 = 등록된 법령 전체)
    P1-->>A: 202 {job_id, request_id}
    A->>P1: POST /kb/documents (multipart)
    P1-->>A: 202 {document_id, job_id, request_id}
    loop 완료될 때까지
        A->>P1: GET /kb/jobs/{job_id}
        P1-->>A: {status, stage?, chunk_count?, changed_articles?, error?}
    end
```

- 더미는 파일을 저장하지 않는다. job은 바로 `done`이 되고, 서버를 재시작하면 초기화된다. 실패 예시로 `job_sample_failed`(stage=embed)가 항상 있다.
