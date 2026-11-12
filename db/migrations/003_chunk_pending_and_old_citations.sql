-- DB-only chunk columns (Evidence contract unchanged).
-- pending_provisions: parts of a current chunk that take effect later, from 기본정보.조문시행일자문자열,
--   e.g. [{"part": "제75조제2항제15호", "effective_date": "2027-07-01"}]. The chunk itself stays current.
-- cited_articles_old: article keys cited as a former version ("구 …(…개정되기 전의 것) 제N조"),
--   kept out of cited_articles so amendment comparison only sees current references.
ALTER TABLE kb.chunks
    ADD COLUMN pending_provisions jsonb NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(pending_provisions) = 'array'),
    ADD COLUMN cited_articles_old text[] NOT NULL DEFAULT '{}';
