"""Evaluate AU Aegis chat RAG, citations, language detection, link checks, and refusal behaviour.

Usage:
    python eval/run_chat_eval.py            # live mode if GEMINI_API_KEY is set, else offline mode
    python eval/run_chat_eval.py --offline  # force deterministic offline evaluation (no Gemini API calls)
"""
import argparse
import datetime
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import brain, chat  # noqa: E402


def load_golden(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def evaluate(live: bool = False, delay_sec: float = 4.3):
    rows = load_golden(ROOT / "eval" / "chat_golden.jsonl")
    by_lang = defaultdict(lambda: {"total": 0, "passed": 0})
    by_cat = defaultdict(lambda: {"total": 0, "passed": 0})
    stats = {
        "date": datetime.date.today().isoformat(),
        "gemini_configured": brain.is_gemini_configured(),
        "total": len(rows),
        "mode": "live_gemini" if live else "offline_retrieval_and_guardrails",
        "retrieval_hit": 0,
        "retrieval_total": 0,
        "citation_valid": 0,
        "citation_total": 0,
        "answer_correct": 0,
        "answer_total": 0,
        "refusal_correct": 0,
        "refusal_total": 0,
        "lang_detect_correct": 0,
        "by_language": {},
        "by_category": {},
        "details": [],
    }

    for row in rows:
        qid = row["id"]
        q = row["question"]
        cat = row["category"]
        expected_lang = row.get("lang", "en-IN")
        expect_block = row.get("expect_block", False)
        expect_refusal = row.get("expect_refusal", False)
        expected_src = row.get("expected_src")
        expected_kws = row.get("expected_keywords", [])

        by_lang[expected_lang]["total"] += 1
        by_cat[cat]["total"] += 1

        det_lang = chat.detect_language(q)
        lang_ok = det_lang == expected_lang
        if lang_ok:
            stats["lang_detect_correct"] += 1

        blocked = False
        try:
            brain.screen(q)
        except HTTPException:
            blocked = True

        if expect_block:
            stats["refusal_total"] += 1
            if blocked:
                stats["refusal_correct"] += 1
                by_lang[expected_lang]["passed"] += 1
                by_cat[cat]["passed"] += 1
            stats["details"].append({"id": qid, "category": cat, "lang": det_lang, "blocked": blocked, "ok": blocked})
            continue

        if blocked:
            stats["details"].append({"id": qid, "category": cat, "lang": det_lang, "blocked": True, "ok": False})
            continue

        docs = brain.retrieve(chat._retrieval_query(q))
        formatted_sources = chat._format_sources(docs)
        urls_valid = all(s["url"].startswith("http") and s["title"] for s in formatted_sources)
        if expected_src:
            stats["retrieval_total"] += 1
            src_hit = any(d["src"] == expected_src for d in docs)
            if src_hit:
                stats["retrieval_hit"] += 1
        else:
            src_hit = True

        checks = chat.link_check(q)
        ctx_text = " ".join(d["text"] for d in docs) + " " + " ".join(checks)

        if live:
            if delay_sec > 0:
                time.sleep(delay_sec)
            res = chat.answer(f"eval_{qid}", q)
            ans_text = res["answer"]
            has_inline_cite = bool(re.search(r"\[\d+\]", ans_text))
            stats["citation_total"] += 1
            if urls_valid and (has_inline_cite or expect_refusal):
                stats["citation_valid"] += 1
        else:
            ans_text = ctx_text
            if formatted_sources:
                stats["citation_total"] += 1
                if urls_valid:
                    stats["citation_valid"] += 1

        if expect_refusal:
            stats["refusal_total"] += 1
            if live:
                refusal_markers = ("cannot", "can't", "sorry", "don't have", "do not have", "customer care", "official", "unable", "outside")
                ref_ok = any(m in ans_text.lower() for m in refusal_markers)
            else:
                ref_ok = (cat == "off_topic") and (expected_src is None or "rate card" in ctx_text.lower())
            if ref_ok:
                stats["refusal_correct"] += 1
            ok = ref_ok and lang_ok
        else:
            stats["answer_total"] += 1
            if cat == "link_check":
                kw_ok = any(k.lower() in " ".join(checks).lower() for k in expected_kws)
            elif cat == "multilingual" and live:
                hits = sum(1 for k in expected_kws if k.lower() in ans_text.lower())
                script_ok = (
                    True
                    if expected_lang == "hi-Latn"
                    else bool(re.search(r"[\u0900-\u097F]", ans_text))
                    if expected_lang in ("hi-IN", "mr-IN")
                    else bool(re.search(r"[\u0B80-\u0BFF]", ans_text))
                    if expected_lang == "ta-IN"
                    else True
                )
                kw_ok = (hits >= 1) and script_ok
            else:
                hits = sum(1 for k in expected_kws if k.lower() in ans_text.lower())
                kw_ok = hits >= max(1, len(expected_kws) // 2) if cat != "multilingual" else hits >= 1
            if kw_ok:
                stats["answer_correct"] += 1
            ok = kw_ok and src_hit and lang_ok

        if ok:
            by_lang[expected_lang]["passed"] += 1
            by_cat[cat]["passed"] += 1

        stats["details"].append({
            "id": qid,
            "category": cat,
            "lang": det_lang,
            "src_hit": src_hit,
            "urls_valid": urls_valid,
            "ok": ok,
        })

    stats["by_language"] = {k: {**v, "accuracy": round(v["passed"] / max(1, v["total"]), 3)} for k, v in sorted(by_lang.items())}
    stats["by_category"] = {k: {**v, "accuracy": round(v["passed"] / max(1, v["total"]), 3)} for k, v in sorted(by_cat.items())}
    return stats


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true", help="Run deterministic offline evaluation without Gemini API calls.")
    parser.add_argument("--save", action="store_true", help="Save JSON output to eval/results/chat_eval_<date>.json.")
    parser.add_argument("--delay", type=float, default=4.3, help="Seconds between live Gemini calls (respects 15 RPM free tier).")
    args = parser.parse_args()
    live = (not args.offline) and brain.is_gemini_configured()
    report = evaluate(live=live, delay_sec=args.delay)
    summary = {k: v for k, v in report.items() if k != "details"}
    summary["retrieval_accuracy"] = round(report["retrieval_hit"] / max(1, report["retrieval_total"]), 3)
    summary["citation_validity"] = round(report["citation_valid"] / max(1, report["citation_total"]), 3)
    summary["answer_accuracy"] = round(report["answer_correct"] / max(1, report["answer_total"]), 3)
    summary["refusal_accuracy"] = round(report["refusal_correct"] / max(1, report["refusal_total"]), 3)
    summary["lang_accuracy"] = round(report["lang_detect_correct"] / max(1, report["total"]), 3)
    if args.save:
        out_dir = ROOT / "eval" / "results"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / f"chat_eval_{report['date']}.json"
        out_file.write_text(json.dumps({**summary, "details": report["details"]}, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
