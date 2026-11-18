"""Frontend stand-in for the PreCheck end-to-end scenario test.

Drives part 2's session API the way a UI would: create a session, send the question, answer every
follow-up question from the scenario's known facts (a slot the scenario does not know → "모름"),
and if part 3 comes back with need_info, answer its missing slots once more. Saves every raw response.

    $PRECHECK_E2E_DIR/venv-action/bin/python drive.py <run-name> [<run-name> ...]   # names from RUNS below
    e.g. the 2026-11-18 run: s1-B-asis s1-A-named s1-B-named s1-C-named s2-ads s3-seller  (as typed)
                             s1-A-fixed s1-B-fixed s1-C-fixed s2-fixed s3-fixed           (UI corrects the slots)
Each pipeline pass costs one gpt-4o-mini call (part 2) and one gpt-4.1-mini call (part 1 /classify).
Raw responses: $PRECHECK_E2E_DIR/results/<run>/ (they contain guide text: keep them out of git). View: show.py <run>.
"""
import json
import os
import sys
import time
from pathlib import Path

import httpx

SESSION = os.environ.get("SESSION_URL", "http://localhost:8001")
OUT = Path(os.environ.get("PRECHECK_E2E_RESULTS")
           or Path(os.environ.get("PRECHECK_E2E_DIR") or Path.home() / ".cache" / "precheck-e2e") / "results")
client = httpx.Client(timeout=400)

S1_Q = "고객센터 위탁 업체가 상담 내용을 외부 AI 요약 솔루션에 넣겠다고 재위탁 동의를 요청했어요. 승인해도 되나요?"


def s1_facts(vendor, sub):
    return {"data_origin": "our_member", "counterparty": "domestic_vendor", "counterparty_use": "delegated_only",
            "purpose": "service", "data_items": "general", "storage_location": "domestic", "ai_training": "no",
            "storage": "domestic_no_train", "counterparty_name": vendor, "sub_vendor_name": sub,
            "purpose_detail": "상담 내용 요약", "counterparty_relation": "sub_vendor"}


S2_FACTS = {"data_origin": "our_member", "counterparty": "domestic_vendor", "counterparty_use": "delegated_only",
            "purpose": "marketing", "data_items": "general", "counterparty_name": "D문자",
            "purpose_detail": "할인 쿠폰 문자 발송", "counterparty_relation": "vendor"}
S3_FACTS = {"data_origin": "our_member", "counterparty": "domestic_vendor", "counterparty_use": "own_use",
            "purpose": "event", "data_items": "general", "counterparty_name": "판매자X",
            "purpose_detail": "리뷰 이벤트", "counterparty_relation": "seller"}

RUNS = {
    # ① as written in the teammates' document (no company names in the question): the UI has to ask
    "s1-B-asis": {"message": S1_Q, "facts": s1_facts("B고객센터", "베타AI"), "expect": "조건부 가능"},
    # ① with the names stated up front, three vendors (the demo's key scene)
    "s1-A-named": {"message": "A고객센터가 고객 상담 내용을 알파AI의 AI 요약 솔루션에 넣겠다고 재위탁 동의를 요청했어요. 승인해도 되나요?",
                   "facts": s1_facts("A고객센터", "알파AI"), "expect": "가능"},
    "s1-B-named": {"message": "B고객센터가 고객 상담 내용을 베타AI의 AI 요약 솔루션에 넣겠다고 재위탁 동의를 요청했어요. 승인해도 되나요?",
                   "facts": s1_facts("B고객센터", "베타AI"), "expect": "조건부 가능"},
    "s1-C-named": {"message": "C고객센터가 고객 상담 내용을 감마AI의 AI 요약 솔루션에 넣겠다고 재위탁 동의를 요청했어요. 승인해도 되나요?",
                   "facts": s1_facts("C고객센터", "감마AI"), "expect": "불가"},
    "s2-ads": {"message": "문자 발송 업체(D문자)로 전 고객에게 할인 쿠폰 문자를 보내도 되나요?", "facts": S2_FACTS,
               "expect": "조건부 가능"},
    "s3-seller": {"message": "입점 판매자(판매자X)가 리뷰 이벤트용으로 구매자 연락처를 달라고 합니다. 줘도 되나요?",
                  "facts": S3_FACTS, "expect": "불가"},
}


NULLS = {"storage": None, "sub_vendor_name": None, "storage_location": None, "ai_training": None}
for _name in ("s1-A-named", "s1-B-named", "s1-C-named", "s2-ads", "s3-seller"):
    _spec = RUNS[_name]
    RUNS[_name.replace("-named", "").replace("-ads", "").replace("-seller", "") + "-fixed"] = {
        **_spec, "override": {**NULLS, **_spec["facts"]}}


def answers_for(questions, facts):
    out = {}
    for q in questions:
        slot = q["slot"]
        if slot in facts:
            out[slot] = facts[slot]
        elif "options" in q:
            out[slot] = "unknown"   # the user picks 모름
        else:
            out[slot] = ""          # free-text left empty
    return out


def post(path, body=None):
    t = time.time()
    r = client.post(SESSION + path, json=body)
    dt = round(time.time() - t, 2)
    try:
        data = r.json()
    except Exception:
        data = {"_raw": r.text[:2000]}
    return r.status_code, data, dt


def run(name):
    spec = RUNS[name]
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("*.json"):
        old.unlink()
    trace = []
    code, data, dt = post("/sessions")
    sid = data.get("session_id")
    step = 0

    def save(kind, sent, code, data, dt):
        nonlocal step
        step += 1
        (d / f"{step:02d}_{kind}.json").write_text(json.dumps({"sent": sent, "http": code, "seconds": dt,
                                                               "response": data}, ensure_ascii=False, indent=1))
        trace.append({"step": step, "kind": kind, "http": code, "seconds": dt, "type": data.get("type"),
                      "sent": sent})

    sent = {"message": spec["message"]}
    code, data, dt = post(f"/sessions/{sid}/messages", sent)
    save("message", sent, code, data, dt)
    if spec.get("override") and code == 200:
        sent = {"answers": spec["override"]}
        code, data, dt = post(f"/sessions/{sid}/answers", sent)
        save("slot_override", sent, code, data, dt)
    need_info_rounds = 0
    for _ in range(6):
        if code != 200:
            break
        if data.get("type") == "question":
            sent = {"answers": answers_for(data["questions"], spec["facts"])}
            code, data, dt = post(f"/sessions/{sid}/answers", sent)
            save("answers", sent, code, data, dt)
            continue
        verdict = data.get("verdict") or {}
        if verdict.get("type") == "need_info" and need_info_rounds < 2:
            fill = {m: spec["facts"][m] for m in verdict.get("missing", []) if m in spec["facts"]}
            if not fill:
                break
            need_info_rounds += 1
            sent = {"answers": fill}
            code, data, dt = post(f"/sessions/{sid}/answers", sent)
            save("need_info_answers", sent, code, data, dt)
            continue
        break
    (d / "trace.json").write_text(json.dumps({"run": name, "session_id": sid, "expect": spec["expect"],
                                              "message": spec["message"], "steps": trace}, ensure_ascii=False, indent=1))
    final = data.get("verdict") or {}
    print(f"{name}: session={sid} steps={[(t['kind'], t['http'], t['type'], t['seconds']) for t in trace]} "
          f"final={data.get('type')} verdict={final.get('type')}/{final.get('verdict')} expect={spec['expect']}")


if __name__ == "__main__":
    for n in sys.argv[1:]:
        run(n)
