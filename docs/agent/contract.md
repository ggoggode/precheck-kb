# contract (source: `schemas/`)

## Enum
- processing_type: collect_use, extra_purpose, provide, entrust, re_entrust, cross_border, ad_message
- risk_factor: sensitive_data, recipient_own_purpose, no_ad_consent, bundled_consent, minor, regulated_sector
- source_type: law, decree, notice, guide, qa, decision, dispute, precedent
- law_area: pipa, network
- status: current, repealed, pending, superseded
- outcome: permitted, not_permitted, violation, case_by_case
- party: provider, recipient, entruster, entrustee, all
- evidence_strength: strong, moderate, weak
- decided_by: rule, llm
- classify_status: ok, insufficient_evidence
- insufficient_reason: no_evidence, citation_not_in_evidence
- job_kind: law_sync, document · job_status: queued, running, done, failed · job_stage: parse, chunk, embed

## Evidence (`?` = nullable)
chunk_id, text, source_type, source_title, law_area, article?, article_key?, section_path?,
effective_date?, amended_date?, published_date?, decision_date?, cited_articles[], status,
processing_types[], obligated_parties[], outcome?, score?, url?
- chunk_id: versioned (`@v…`) for law, decree, notice, guide, qa: `PIPA:17:1@v2023-09-15`, `GUIDE_UNIFIED:3-2@v2025-07`. Unversioned for cases: `PREC:2016do13263`, `DEC:PIPC-2024-015`
- article_key: `{LAW}:{article}[:{paragraph}]`, branch article `PIPA:28-8`. Law codes: `PIPA`, `NETWORK_ACT`
- cited_articles: article-level keys only (`PIPA:17`). Dates: ISO `YYYY-MM-DD`
- status: `current` = in force · `pending` = not yet in force · `superseded` = replaced by a newer version (old law versions and old guide editions) · `repealed` = deleted or abolished

## ClassifyResult
`{ status, issues[{ type|null, reason, decided_by, cited_chunk_ids[], evidence_strength, branches[{ "if": {slot: value}, type }] }], risk_factors[], legal_requirements[{ party, code?, text, cited_chunk_ids[] }], insufficient[{ topic, reason }] }`
- The branch key is serialized as `"if"` (Python field `if_`, alias)

## KB models
- DocumentInfo `{document_id, title, source_type, law_area, version, published_date, status}`. document_id = `{CODE}@v{version}`
- HistoryEntry [provisional] `{version, effective_date, amended_date, status, chunk_id}`
- Related [provisional] `{delegated: chunk_id[], guide_sections: chunk_id[], cases: [{chunk_id, source_type, outcome, decision_date}]}`
- Job `{job_id, kind, status, stage?, chunk_count?, changed_articles?, error?}`: stage only when running/failed; changed_articles only for law_sync

## Endpoints
| method path | request | response |
|---|---|---|
| POST /search | `{query, slots?:dict, filters?:{source_types?, as_of?}, top_k_per_source=3 (1..20), request_id?}` | `{query_tags: processing_type[], evidences[], request_id}` |
| POST /classify | `{query, slots:dict, evidences_with_labels: [{chunk_id, ...extra}], request_id?}` | ClassifyResult + `request_id` |
| GET /kb/chunks/{chunk_id} | - | Evidence (`score=null`), any status |
| GET /kb/documents | `?source_type=` | DocumentInfo[] |
| POST /kb/documents | multipart: file, title, source_type (guide/qa/decision/dispute/precedent), law_area, published_date, source_url?, exclude_ids? (comma string) | 202 `{document_id, job_id, request_id}` |
| POST /kb/laws/sync | `{law_codes?: str[]}` (body optional; omitted = all registered laws) | 202 `{job_id, request_id}` |
| GET /kb/jobs/{job_id} | - | Job |
| GET /kb/articles/{article_key}/history | [provisional] paragraph key truncated to article | HistoryEntry[] newest first |
| GET /kb/chunks/{chunk_id}/related | [provisional] | Related (empty lists if no fixture) |
| GET /health | - | `{"status":"ok"}` |
- request_id: if missing, part 1 generates it (uuid4 hex). Used for per-stage latency. Ingest endpoints always generate it.

## Errors
- `{"error": {"code", "message", "request_id"}}`
- 400 `INVALID_INPUT`: validation failure, malformed JSON, upload source_type law/decree/notice. No 422 (removed from OpenAPI)
- 404 `NOT_FOUND`: unknown chunk_id, article_key, or job_id
- `HTTP_ERROR`: fallback code for other HTTP errors (e.g. 405)

## Invariants
- `cited_chunk_ids` ⊆ input evidence chunk_ids. All fixture cross-references resolve to `evidences.json`
- Amendment comparison is article-level (`{LAW}:{article}`); current chunks of the same article share `amended_date`
- `status` is computed by part 1 as of `as_of`. `/search` returns only `current`/`pending`; `superseded`/`repealed` only via `/kb/chunks/{id}` and history
- `query_tags` are not a classification. `/classify` never returns permitted/not permitted. `legal_requirements` = what the law requires
- `risk_factors` never duplicate processing_type values. `branches` are per issue; `type=null` ⇔ branches non-empty
- evidence_strength: strong = law + (guide|case) · moderate = law only | guide + case · weak = case or qa only
- `status=insufficient_evidence` → `issues=[]`
- source_type has no `internal`; the KB holds no company documents

## Dummy behavior (anything else is forbidden)
- /search: keep status ∈ {current, pending} → filter by source_types → score desc per source_type → top_k_per_source each. query_tags fixed, as_of ignored
- /classify, in order:
  1. Empty evidences_with_labels → `insufficient_evidence`, `issues=[]`, `insufficient=[{topic: query, reason: no_evidence}]`
  2. `slots.counterparty_use` ∈ {delegated_only, own_use} → the type=null issue takes the branch type, `branches=[]`, `decided_by=rule`, reason updated
  3. Citation verification: drop cited ids not in input. Issue left with none → `insufficient {topic: type or "undetermined", reason: citation_not_in_evidence}`. Legal_requirement left with none → dropped. No issues left → `insufficient_evidence`
  4. Recompute evidence_strength by the rule from the remaining cited chunks' source_type (input evidence field first, else fixture by chunk_id). Combination the rule does not define → keep fixture value
- Lookups (chunks, documents, history, related) read fixtures
- Ingest stores no files; creates an in-memory job: status=done, chunk_count=12, changed_articles fixed for law_sync. Seed job `job_sample_failed` (document, failed, stage=embed). Reset on restart
