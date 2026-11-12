"""Article references → article-level keys ({CODE}:{조}[-{가지}]).

parse_reference_list handles structured reference lists such as a precedent's 참조조문:
    "[1] 헌법 제10조, 개인정보 보호법 제1조, 제3조 제1항, 구 개인정보 보호법(2013. 8. 6. 법률
     제11990호로 개정되기 전의 것) 제16조 제1항, 제2항(현행 제16조 제3항 참조) / [2] ..."
- A comma/slash-separated part either names a law ("<법령명> 제N조…") or continues the previous one ("제N조…").
- "구 <법령명>(… 개정되기 전의 것)" = a former version → cited_articles_old, not cited_articles.
- Parentheticals are dropped before splitting (dates, "현행 … 참조" hints).
- Laws outside the KB (헌법, 형법, …) are recognised as boundaries and ignored.
"""
import re
from collections.abc import Mapping

_PAREN = re.compile(r"\([^()]*\)")
_MARKER = re.compile(r"\[\d+\]")
_ARTICLE = re.compile(r"제(\d+)조(?:의(\d+))?")
_OLD = re.compile(r"^구\s+")


def article_key(code: str, no: str | int, branch: str | int | None = None) -> str:
    return f"{code}:{no}-{branch}" if branch not in (None, "", "0", 0) else f"{code}:{no}"


def _strip_parens(text: str) -> str:
    prev = None
    while prev != text:
        prev, text = text, _PAREN.sub(" ", text)
    return text


def parse_reference_list(text: str, law_codes: Mapping[str, str]) -> tuple[list[str], list[str]]:
    """(cited_articles, cited_articles_old), article-level, de-duplicated in order of appearance.

    law_codes maps an exact law name (e.g. "개인정보 보호법") to its KB code (e.g. "PIPA").
    """
    text = _strip_parens(_MARKER.sub(" ", text.replace("<br/>", " ")))
    current: list[str] = []
    old: list[str] = []
    law: tuple[str | None, bool] = (None, False)  # (code or None if outside the KB, is_old)
    for part in re.split(r"[,/]", text):
        part = " ".join(part.split())
        m = _ARTICLE.search(part)
        if not m:
            continue  # e.g. "제2항" continuing the previous article: article-level keys only
        prefix = part[:m.start()].strip()
        if prefix:
            is_old = bool(_OLD.match(prefix))
            law = (law_codes.get(_OLD.sub("", prefix)), is_old)
        code, is_old = law
        if code is None:
            continue
        key = article_key(code, m.group(1), m.group(2))
        target = old if is_old else current
        if key not in target:
            target.append(key)
    return current, old
