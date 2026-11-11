-- DB-only: the law in-force date a guide/QA edition describes (e.g. SPAM_GUIDE v2025-12 → 2025-10-01).
-- NULL when unknown. Not an Evidence field; part 2 can compare it with the current law's effective_date
-- for an "older than current law" warning.
ALTER TABLE kb.documents ADD COLUMN basis_date date;
