"""PDF → parsed records, driven by the `parse:` block of each manual_download entry in data/sources.yaml.

Layouts (picked from the keys present in `parse:`):
- sections     (GUIDE_UNIFIED): contents page → chapters/sections; body headings; boxes (질의 응답, 사례, 참고, 판례)
- sections+qa  (SPAM_GUIDE):    same, plus a Q&A appendix (`qa_part`: groups NN. / items NN-NN)
- qa_items     (QA):            one item per page ("question" + "Q n" + answer); contents give § articles
Core functions take page texts, so tests need no PDF. Regexes come from the manifest, never from code.
"""
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

BULLET = re.compile(r"^\s*(?:[•○◦▪■□※➡‣\-–]|[①-⑳]|\(\d+\)|\d+\)|[가-하]\.\s|\d+\.(?!\d))")
ROMAN = {r: i + 1 for i, r in enumerate("ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ")}
MIN_PAGE_CHARS = 50
SHORT_LINE = 25  # wrapped body lines are near full width; shorter lines are cells/labels/headings
SENTENCE_END = re.compile(r"[.?!:。]\s*$")


@dataclass
class Page:
    label: str  # PDF page number, "12L"/"12R" for split spreads
    text: str


@dataclass
class Parsed:
    records: list[dict] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


def norm(s: str | None) -> str:
    return re.sub(r"\s+", "", s or "")


def page_numbers(spec: str | None, total: int) -> list[int]:
    if not spec:
        return list(range(1, total + 1))
    out: list[int] = []
    for part in str(spec).split(","):
        a, _, b = part.strip().partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return [n for n in out if 1 <= n <= total]


# ---------------------------------------------------------------- loading / cleaning
def load_pdf(path, cfg: dict) -> tuple[list[Page], list[Page]]:
    """(all pages unsplit, body pages split if spread) — contents are read from the unsplit pages."""
    import pymupdf

    doc = pymupdf.open(path)
    raw = [Page(str(i + 1), p.get_text()) for i, p in enumerate(doc)]
    body: list[Page] = []
    for n in page_numbers(cfg.get("body_pages"), len(doc)):
        p = doc[n - 1]
        r = p.rect
        if cfg.get("spread") and r.width > r.height:
            body.append(Page(f"{n}L", p.get_text(clip=pymupdf.Rect(r.x0, r.y0, r.x1 / 2, r.y1))))
            body.append(Page(f"{n}R", p.get_text(clip=pymupdf.Rect(r.x1 / 2, r.y0, r.x1, r.y1))))
        else:
            body.append(Page(str(n), p.get_text()))
    return raw, body


def strip_chars(text: str, chars: list[str]) -> str:
    for c in chars:
        text = text.replace(c, "")
    return text


def _digits(line: str) -> str:
    return re.sub(r"\d+", "#", " ".join(line.split()))


def clean_pages(pages: list[Page], cfg: dict, defaults: dict) -> tuple[list[Page], dict]:
    """strip chars → drop_lines → lines repeated on > ratio of pages (except keep_lines) → skip empty/divider pages."""
    chars = defaults.get("strip_chars", [])
    drops = [re.compile(x) for x in cfg.get("drop_lines", [])]
    keeps = [re.compile(x) for x in cfg.get("keep_lines", [])]
    ratio = defaults.get("drop_repeated_ratio", 0.5)
    stage1 = []
    for p in pages:
        lines = [ln for ln in strip_chars(p.text, chars).split("\n") if not any(d.match(ln) for d in drops)]
        stage1.append((p.label, lines))
    counts: Counter[str] = Counter()
    for _, lines in stage1:
        counts.update({_digits(ln) for ln in lines if ln.strip()})
    repeated = {k for k, n in counts.items() if n > ratio * len(pages)}
    divider = re.compile(cfg["divider_page"]) if cfg.get("divider_page") else None
    out, skipped = [], []
    for label, lines in stage1:
        kept = [ln for ln in lines if any(k.match(ln) for k in keeps) or _digits(ln) not in repeated]
        text = "\n".join(kept).strip("\n") + "\n"
        if len(text.strip()) < MIN_PAGE_CHARS or (divider and divider.fullmatch(text.lstrip())):
            skipped.append(label)
            continue
        out.append(Page(label, text))
    return out, {"repeated_lines_dropped": sorted(repeated), "pages_skipped": skipped}


def paragraphs(lines: list[str], join: str = "trailing_space") -> list[str]:
    """Rebuild paragraphs. A new paragraph starts at a bullet-like line, after a line ending a sentence
    (. ? ! :), or after a short line (< SHORT_LINE chars: table cell, label, heading). Otherwise the line
    continues the previous one, joined with " " if that line ended with a space, else "" (wrap inside a word)."""
    out: list[str] = []
    prev = ""
    for ln in lines:
        if not ln.strip():
            continue
        ends_sentence = bool(SENTENCE_END.search(prev))
        short_prev = 0 < len(prev.strip()) < SHORT_LINE
        if not out or BULLET.match(ln) or ends_sentence or short_prev:
            out.append(ln.strip())
        else:
            sep = " " if (join != "trailing_space" or prev.endswith(" ")) else ""
            out[-1] += sep + ln.strip()
        prev = ln
    return [" ".join(p.split()) for p in out]


def _stream(pages: list[Page]) -> tuple[str, list[tuple[int, str]]]:
    text, offsets = "", []
    for p in pages:
        offsets.append((len(text), p.label))
        text += p.text if p.text.endswith("\n") else p.text + "\n"
    return text, offsets


def _page_at(offsets: list[tuple[int, str]], pos: int) -> str:
    label = offsets[0][1] if offsets else ""
    for off, lab in offsets:
        if off > pos:
            break
        label = lab
    return label


# ---------------------------------------------------------------- contents
def contents_sections(text: str, cc: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """Contents page → chapters, sections (with their chapter), items. Order preserved."""
    marks = []
    if cc.get("chapter"):
        marks += [(m.start(), "chapter", m) for m in re.finditer(cc["chapter"], text, re.M)]
    marks += [(m.start(), "section", m) for m in re.finditer(cc["section"], text, re.M)]
    if cc.get("item"):
        marks += [(m.start(), "item", m) for m in re.finditer(cc["item"], text, re.M)]
    chapters, sections, items = [], [], []
    chapter = None
    for _, kind, m in sorted(marks, key=lambda x: x[0]):
        g = m.groupdict()
        if kind == "chapter":
            chapter = {"num": g["num"], "title": " ".join(g["title"].split()), "page": int(g["page"])}
            chapters.append(chapter)
        elif kind == "section":
            sections.append({"num": int(g["num"]), "title": " ".join(g["title"].split()),
                             "page": int(g["page"]), "chapter": chapter["num"] if chapter else None})
        else:
            items.append({"title": " ".join(g["title"].split()), "page": int(g["page"]),
                          "chapter": chapter["num"] if chapter else None})
    return chapters, sections, items


# ---------------------------------------------------------------- boxes / qa blocks
def split_boxes(lines: list[str], boxes: dict) -> list[tuple[str, list[str]]]:
    """Body lines → [(kind, lines)]; a box start line opens a box that runs to the next box or the end."""
    starts = {k: re.compile(v["start"]) for k, v in boxes.items() if k != "qa"}
    out: list[tuple[str, list[str]]] = [("body", [])]
    for ln in lines:
        kind = next((k for k, rx in starts.items() if rx.match(ln)), None)
        if kind:
            out.append((kind, [ln]))
        else:
            out[-1][1].append(ln)
    return [(k, ls) for k, ls in out if any(x.strip() for x in ls)]


def qa_block_items(lines: list[str], qa: dict) -> list[dict]:
    """질의 응답 box: question lines (ending in '?') then answer lines starting with ➡ (+ continuations).
    After an answer, a non-➡ line starts a new question only if a '?' line follows within 3 lines with no ➡."""
    q_end, ans = re.compile(qa["question_end"]), re.compile(qa["answer"])
    items: list[dict] = []
    state, cur = "question", {"q": [], "a": []}
    for i, ln in enumerate(lines):
        if not ln.strip():
            continue
        if ans.match(ln):
            state = "answer"
            cur["a"].append(ln)
            continue
        if state == "answer":
            ahead = [x for x in lines[i:i + 3] if x.strip()]
            starts_question = False
            for x in ahead:
                if ans.match(x):
                    break
                if q_end.search(x):
                    starts_question = True
                    break
            if starts_question:
                items.append(cur)
                cur, state = {"q": [ln], "a": []}, "question"
            else:
                cur["a"].append(ln)
        else:
            cur["q"].append(ln)
    if cur["q"] or cur["a"]:
        items.append(cur)
    return [{"question": " ".join(paragraphs(it["q"])), "answer": paragraphs(it["a"])}
            for it in items if it["q"] and it["a"]]


# ---------------------------------------------------------------- layout: sections (+qa)
def _heading_ok(line_title: str, wanted: str) -> bool:
    """Body title equals the contents title, optionally followed by one parenthetical
    (GUIDE Ⅷ.1: contents "…특례규정 삭제", body "…특례규정 삭제(법 제39조의6 삭제)")."""
    got, want = norm(line_title), norm(wanted)
    if got == want:
        return True
    rest = got[len(want):] if got.startswith(want) else ""
    return bool(re.fullmatch(r"\([^()]*\)", rest))


def parse_sections(pages: list[Page], contents_text: str, cfg: dict, defaults: dict) -> Parsed:
    chapters, sections, items = contents_sections(contents_text, cfg["contents"])
    join = defaults.get("join_wrapped_lines", "trailing_space")
    # spread layouts repeat section lists on chapter cover pages: drop pages that are only headings
    titles = {norm(f"{s['num']}. {s['title']}") for s in sections}
    pages = [p for p in pages if not _is_toc_like(p.text, titles)]
    stream, offsets = _stream(pages)

    qa_start = len(stream)
    if cfg.get("qa_part"):
        m = re.search(cfg["qa_part"]["item"], stream, re.M)
        qa_start = m.start() if m else len(stream)
        # back up to the group line just before the first item
        g = None
        for g in re.finditer(cfg["qa_part"]["group"], stream[:qa_start], re.M):
            pass
        if g and qa_start - g.end() < 5:
            qa_start = g.start()
    body = stream[:qa_start]

    events: list[tuple[int, int, str, dict]] = []
    chapter_titles = {c["num"]: c["title"] for c in chapters}
    if cfg.get("chapter") and not chapters:  # no contents chapters (spread layout): longest body variant wins
        for m in re.finditer(cfg["chapter"], body, re.M):
            t = " ".join(m.group("title").split())
            if len(t) > len(chapter_titles.get(m.group("num"), "")):
                chapter_titles[m.group("num")] = t
    if cfg.get("chapter"):
        last = None
        for m in re.finditer(cfg["chapter"], body, re.M):
            g = m.groupdict()
            num = g["num"]
            title = " ".join(f"{g['title']} {g.get('law') or ''}".split())
            if chapters and not (num in chapter_titles and norm(title) == norm(chapter_titles[num])):
                continue
            if num == last:
                continue
            last = num
            events.append((m.start(), m.end(), "chapter", {"num": num, "title": chapter_titles.get(num, title)}))
    # sections: matched in contents order, each after the previous one
    sec_rx = re.compile(cfg["section"], re.M)
    pos = 0
    found_sections = []
    for s in sections:
        for m in sec_rx.finditer(body, pos):
            g = m.groupdict()
            if int(g["num"]) == s["num"] and _heading_ok(g["title"], s["title"]):
                events.append((m.start(), m.end(), "section", s))
                found_sections.append(s)
                pos = m.end()
                break
    sec_spans = {e[0] for e in events if e[2] == "section"}
    for it in items:
        tmpl = cfg["contents"].get("item_heading", r"^‣\s*{title}\s*$")
        m = re.search(tmpl.replace("{title}", re.escape(it["title"])), body, re.M)
        if m:
            events.append((m.start(), m.end(), "subsection", {"num": None, "title": f"‣ {it['title']}"}))
    if cfg.get("subsection"):
        for m in re.finditer(cfg["subsection"], body, re.M):
            if m.start() in sec_spans:
                continue
            g = m.groupdict()
            events.append((m.start(), m.end(), "subsection", {"num": g["num"], "title": " ".join(g["title"].split())}))
    events.sort(key=lambda e: e[0])
    # drop events nested inside an earlier event's span
    kept, end = [], -1
    for e in events:
        if e[0] >= end:
            kept.append(e)
            end = e[1]

    records: list[dict] = []
    ctx = {"chapter": None, "section": None, "subsection": None}
    boxes = cfg.get("boxes", {})
    qa_title = re.compile(boxes["qa"]["start"]) if "qa" in boxes else None

    def flush(start: int, stop: int):
        seg = body[start:stop]
        lines = seg.split("\n")
        if not any(x.strip() for x in lines) or ctx["chapter"] is None:
            return
        chap, sec, sub = ctx["chapter"], ctx["section"], ctx["subsection"]
        base = {
            "unit_id": f"{ROMAN.get(chap['num'], chap['num'])}" + (f"-{sec['num']}" if sec else ""),
            "chapter": f"{chap['num']}. {chap['title']}",
            "section": f"{sec['num']}. {sec['title']}" if sec else None,
            "subsection": (f"{sub['num']} {sub['title']}" if sub and sub["num"] else (sub["title"] if sub else None)),
            "page": _page_at(offsets, start),
        }
        if sub and qa_title and qa_title.match(sub["title"]):
            for it in qa_block_items(lines, boxes["qa"]):
                records.append({**base, "kind": "qa", "question": it["question"], "answer": it["answer"]})
            return
        for kind, ls in split_boxes(lines, boxes):
            # a box's start line (사례 / 참고 ┃ … / 판례) is its own paragraph, never glued to the text
            paras = paragraphs(ls, join) if kind == "body" else [ls[0].strip(), *paragraphs(ls[1:], join)]
            paras = [x for x in paras if x]
            if paras:
                records.append({**base, "kind": kind, "paragraphs": paras})

    cursor = 0
    for start, stop, kind, data in kept:
        flush(cursor, start)
        cursor = stop
        if kind == "chapter":
            ctx = {"chapter": data, "section": None, "subsection": None}
        elif kind == "section":
            if data.get("chapter") and (ctx["chapter"] is None or ctx["chapter"]["num"] != data["chapter"]):
                ctx["chapter"] = {"num": data["chapter"], "title": chapter_titles.get(data["chapter"], data["chapter"])}
            ctx["section"], ctx["subsection"] = data, None
        else:
            chap_title = ctx["chapter"]["title"] if ctx["chapter"] else ""
            if norm(data["title"]) and norm(data["title"]) in norm(chap_title):
                continue  # body repeats the chapter title as "1 / <chapter title>" (e.g. GUIDE Ⅲ)
            ctx["subsection"] = data
    flush(cursor, len(body))

    stats = {
        "contents_chapters": len(chapters), "contents_sections": len(sections),
        "chapters_found": len({e[3]["num"] for e in kept if e[2] == "chapter"}) if cfg.get("chapter") else None,
        "sections_found": len(found_sections),
        "sections_missing": [f"{s['chapter']} {s['num']}. {s['title']}" for s in sections if s not in found_sections],
    }
    if cfg.get("qa_part"):
        last_sec = found_sections[-1] if found_sections else None
        last_chap = next((e[3] for e in reversed(kept) if e[2] == "chapter"), None)
        ctx_path = {"chapter": f"{last_chap['num']}. {chapter_titles.get(last_chap['num'], last_chap['title'])}" if last_chap else None,
                    "section": f"{last_sec['num']}. {last_sec['title']}" if last_sec else None}
        qa_recs = parse_qa_part(stream[qa_start:], cfg["qa_part"], join, _page_at(offsets, qa_start), ctx_path)
        records += qa_recs
        stats["qa_items"] = len(qa_recs)
    stats["boxes"] = dict(Counter(r["kind"] for r in records))
    return Parsed(records, stats)


def _is_toc_like(text: str, heading_titles: set[str]) -> bool:
    lines = [ln for ln in text.split("\n") if ln.strip()]
    heads = [ln for ln in lines if norm(ln) in heading_titles]
    rest = sum(len(ln.strip()) for ln in lines if norm(ln) not in heading_titles)
    return len(heads) >= 2 and rest < 80


def parse_qa_part(text: str, qp: dict, join: str, page: str, ctx: dict | None = None) -> list[dict]:
    """SPAM appendix: group line "NN. title (제N조…)", item "NN-NN question…", answer lines start with "- "."""
    group_rx, item_rx, ans_rx = re.compile(qp["group"]), re.compile(qp["item"]), re.compile(qp["answer"])
    out: list[dict] = []
    group: dict | None = None
    cur: dict | None = None

    def close():
        if cur and cur["q"] and cur["a"]:
            out.append({
                "kind": "qa", "unit_id": qp.get("id", "QA-{group}-{n}").format(group=cur["group"], n=cur["n"]),
                "chapter": (ctx or {}).get("chapter"), "section": (ctx or {}).get("section"),
                "subsection": f"{group['group']}. {group['title']}" if group else None,
                "group": cur["group"], "group_title": group["title"] if group else None,
                "group_article": group["article"] if group else None,
                "question": " ".join(paragraphs(cur["q"], join)), "answer": paragraphs(cur["a"], join),
                "page": page,
            })

    for ln in text.split("\n"):
        if not ln.strip():
            continue
        m = item_rx.match(ln)
        if m:
            close()
            cur = {"group": m.group("group"), "n": m.group("n"), "q": [ln[m.end():]], "a": [], "state": "q"}
            continue
        g = group_rx.match(ln)
        if g and not ans_rx.match(ln):
            close()
            cur = None
            group = {"group": g.group("group"), "title": " ".join(g.group("title").split()), "article": g.group("article")}
            continue
        if cur is None:
            continue
        if ans_rx.match(ln):
            cur["state"] = "a"
        cur["a" if cur["state"] == "a" else "q"].append(ln)
    close()
    return out


# ---------------------------------------------------------------- layout: qa_items
def contents_qa(text: str, cc: dict) -> list[dict]:
    text = "\n".join(ln.rstrip() for ln in text.split("\n"))
    chapters = [(m.start(), f"{m.group('num')}. {' '.join(m.group('title').split())}")
                for m in re.finditer(cc["chapter"], text, re.M)]
    art = re.compile(cc["article_ref"])
    new = re.compile(cc["new_marker"]) if cc.get("new_marker") else None
    out = []
    for m in re.finditer(cc["item"], text, re.M):
        chapter = next((c for p, c in reversed(chapters) if p < m.start()), None)
        question = " ".join(paragraphs(m.group("question").split("\n")))
        is_new = bool(new and new.search(question))
        out.append({
            "n": int(m.group("n")),
            "question": new.sub("", question) if is_new else question,
            "is_new": is_new,
            "articles": [(a.group("no"), a.group("branch")) for a in art.finditer(m.group("articles"))],
            "page": int(m.group("page")),
            "chapter": chapter,
        })
    return out


def parse_qa_items(pages: list[Page], contents_text: str, cfg: dict, defaults: dict) -> Parsed:
    join = defaults.get("join_wrapped_lines", "trailing_space")
    toc = {c["n"]: c for c in contents_qa(contents_text, cfg["contents"])}
    item_rx = re.compile(cfg["item"], re.M)
    items: list[dict] = []
    for p in pages:
        m = item_rx.search(p.text)
        if m:
            n = int(m.group("n"))
            c = toc.get(n, {})
            items.append({
                "kind": "qa", "unit_id": f"{n:03d}", "n": n, "chapter": c.get("chapter"),
                "question": " ".join(paragraphs(m.group("question").split("\n"), join)),
                "answer_lines": p.text[m.end():].split("\n"), "page": p.label,
                "gold_articles": c.get("articles", []),
                "contents_question": c.get("question"),
                "is_new": c.get("is_new", False),
            })
        elif items:
            items[-1]["answer_lines"] += p.text.split("\n")
    for it in items:
        it["answer"] = paragraphs(it.pop("answer_lines"), join)
    nums = [it["n"] for it in items]
    stats = {
        "contents_items": len(toc), "items": len(items),
        "sequential": nums == list(range(1, len(nums) + 1)),
        "question_mismatch": [it["n"] for it in items
                              if it["contents_question"] and norm(it["question"]) != norm(it["contents_question"])],
    }
    return Parsed(items, stats)


# ---------------------------------------------------------------- entry
def parse_pdf(path, cfg: dict, defaults: dict) -> Parsed:
    raw, body = load_pdf(path, cfg)
    cleaned, clean_stats = clean_pages(body, cfg, defaults)
    chars = defaults.get("strip_chars", [])
    contents_pages = page_numbers(cfg["contents"]["pages"], len(raw))
    contents_text = strip_chars("\n".join(raw[n - 1].text for n in contents_pages), chars)
    if "item" in cfg:
        result = parse_qa_items(cleaned, contents_text, cfg, defaults)
    else:
        result = parse_sections(cleaned, contents_text, cfg, defaults)
    result.stats.update({"pages_skipped": clean_stats["pages_skipped"],
                         "repeated_lines_dropped": len(clean_stats["repeated_lines_dropped"])})
    return result
