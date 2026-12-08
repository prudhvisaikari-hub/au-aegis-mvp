"""Module 2: IPO note automation. LLM extracts and writes; Python validates and does the maths; an analyst approves."""
import io
import json
import re
import time
import uuid
from pathlib import Path
import pdfplumber
from pypdf import PdfReader
from docx import Document
from openpyxl import Workbook
from .brain import llm, ROOT, audit, recent_events, STORE

NOTES = {}
OUT = ROOT / "outputs"
DRAFTS_FILE = OUT / "ipo_drafts.json"
VALID_STATUSES = ("Draft", "In Review", "Approved", "Rejected")

ISSUE_SCHEMA = """Return JSON: {
"company": str, "business_summary": str,
"price_band_low": num, "price_band_high": num,
"issue_size_cr": num, "fresh_issue_cr": num, "ofs_cr": num,
"shares_post_issue_cr": num, "net_debt_cr": num,
"source_pages": {"company": int, "business_summary": int, "price_band": int, "issue_size_cr": int, "shares_post_issue_cr": int, "net_debt_cr": int}
} Use null when absent. Amounts in INR crore. Every source_pages value must be the [p.N] integer page number."""

FIN_SCHEMA = """Return JSON: {
"unit_note": str,
"financials": [{"year": str, "revenue_cr": num, "ebitda_cr": num, "pat_cr": num, "unit": str, "restated": bool, "source_page": int}]
} Convert or report unit ("INR crore", "INR lakhs", or "INR million"). Order chronologically (oldest to latest). Include exact [p.N] source_page per row."""

PROMOTER_SCHEMA = """Return JSON: {
"promoters": [{"name": str, "role": str, "pre_issue_pct": num, "source_page": int}]
} Use null when absent. Include [p.N] source_page."""

RISK_SCHEMA = """Return JSON: {
"risks": [{"risk": str, "category": str, "source_page": int}]
} Extract top 6-8 material risks with category (Business/Financial/Regulatory/Cyber) and [p.N] source_page."""


def _load_drafts():
    for row in STORE.list_ipo_drafts():
        d = STORE.get_ipo_draft(row["id"])
        if d:
            NOTES[row["id"]] = d
    if DRAFTS_FILE.exists():
        try:
            data = json.loads(DRAFTS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for nid, d in data.items():
                    if nid not in NOTES:
                        NOTES[nid] = d
                        STORE.save_ipo_draft(nid, d)
        except Exception:
            pass


def _save_drafts():
    OUT.mkdir(exist_ok=True)
    DRAFTS_FILE.write_text(json.dumps(NOTES, indent=2, default=str), encoding="utf-8")
    for nid, d in NOTES.items():
        STORE.save_ipo_draft(nid, d)


def _format_table(tbl) -> str:
    rows = []
    for row in tbl or []:
        cells = [re.sub(r"\s+", " ", (c or "").strip()) for c in row]
        if any(cells):
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def read_pages(name: str, data: bytes) -> list[dict]:
    """Extract page-aware text (and pdfplumber tables for PDFs) with 1-based page numbers."""
    if name.lower().endswith(".pdf"):
        pages = []
        try:
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                for i, page in enumerate(pdf.pages):
                    txt = (page.extract_text() or "").strip()
                    tables = page.extract_tables() or []
                    t_txt = "\n\n".join(_format_table(t) for t in tables if t)
                    combined = txt
                    if t_txt and t_txt not in txt:
                        combined = f"{txt}\n\n[TABLE]\n{t_txt}".strip()
                    pages.append({"page": i + 1, "text": combined})
        except Exception:
            reader = PdfReader(io.BytesIO(data))
            pages = [{"page": i + 1, "text": (p.extract_text() or "").strip()} for i, p in enumerate(reader.pages)]
        return pages

    raw = data.decode("utf-8", "ignore")
    # Support explicit [p.N] markers in text files, otherwise paginate cleanly
    markers = list(re.finditer(r"\[p\.(\d+)\]", raw))
    if markers:
        pages = []
        for idx, m in enumerate(markers):
            pnum = int(m.group(1))
            start = m.end()
            end = markers[idx + 1].start() if idx + 1 < len(markers) else len(raw)
            pages.append({"page": pnum, "text": raw[start:end].strip()})
        return pages
    chunk_size = 2500
    return [
        {"page": i + 1, "text": raw[i * chunk_size : (i + 1) * chunk_size].strip()}
        for i in range(max(1, (len(raw) + chunk_size - 1) // chunk_size))
    ]


def read(name: str, data: bytes) -> str:
    return "\n".join(f"[p.{p['page']}] {p['text']}" for p in read_pages(name, data))


def _select_pages(pages: list[dict], keywords: tuple[str, ...], max_chars: int = 24000) -> str:
    raw_scores = []
    for idx, p in enumerate(pages):
        low = p["text"].lower()
        hits = sum(low.count(k) for k in keywords)
        score = hits * 10 + (3 if idx == 0 else 0)
        raw_scores.append(score)
    # Boost continuation pages immediately following a high-scoring page (split tables)
    scored = []
    for idx, p in enumerate(pages):
        boost = 6 if (idx > 0 and raw_scores[idx - 1] >= 10) else 0
        scored.append((raw_scores[idx] + boost, p["page"], p["text"]))
    scored.sort(key=lambda x: (-x[0], x[1]))
    chosen, total = [], 0
    for _, pnum, ptxt in scored:
        entry = f"[p.{pnum}] {ptxt}"
        if total + len(entry) > max_chars and chosen:
            break
        chosen.append((pnum, entry))
        total += len(entry)
    chosen.sort(key=lambda x: x[0])
    return "\n\n".join(e for _, e in chosen)


def _unit_divisor(unit_str: str) -> tuple[float, str]:
    u = (unit_str or "").lower()
    if ("lakh" in u or "lac" in u) and "crore" not in u:
        return 100.0, "INR lakhs"
    if "million" in u and "crore" not in u:
        return 10.0, "INR million"
    return 1.0, ""


def normalize_units(x: dict) -> tuple[dict, list[dict]]:
    """Normalize financial figures reported in lakhs/millions into INR crores and prefer restated rows."""
    notes = []
    out = dict(x)
    table_div, table_unit = _unit_divisor(out.get("unit_note") or "")
    norm_rows = []
    for row in out.get("financials") or []:
        r = dict(row)
        raw_unit = (r.get("unit") or "").strip()
        if raw_unit:
            div, src_u = _unit_divisor(raw_unit)
        else:
            div, src_u = table_div, table_unit
        if div != 1.0:
            for k in ("revenue_cr", "ebitda_cr", "pat_cr"):
                if isinstance(r.get(k), (int, float)):
                    r[k] = round(float(r[k]) / div, 2)
            r["unit"] = "INR crore"
            notes.append({
                "level": "info",
                "field": f"financials.{r.get('year', '?')}",
                "message": f"Normalized {r.get('year', '?')} from {src_u} to INR crore (/{int(div)}).",
            })
        norm_rows.append(r)

    # Deduplicate same fiscal year (preferring restated=True or later row)
    by_yr: dict[str, dict] = {}
    order: list[str] = []
    for r in norm_rows:
        yr_key = re.sub(r"\s*\(.*?\)", "", str(r.get("year") or "")).strip().upper()
        if not yr_key:
            continue
        if yr_key not in by_yr:
            by_yr[yr_key] = r
            order.append(yr_key)
        else:
            prev = by_yr[yr_key]
            if r.get("restated") or not prev.get("restated"):
                by_yr[yr_key] = r
                notes.append({
                    "level": "info",
                    "field": f"financials.{yr_key}",
                    "message": f"Used restated/latest {yr_key} figure (p.{r.get('source_page', '?')}) over duplicate row.",
                })
    deduped = [by_yr[k] for k in order]
    if table_div != 1.0:
        out["unit_note"] = f"INR crore (normalized from {table_unit})"
    elif any("Normalized" in n["message"] for n in notes):
        out["unit_note"] = "INR crore (mixed units normalized)"
    out["financials"] = deduped
    return out, notes


def validate_extracted(x: dict) -> list[dict]:
    """Run deterministic financial sanity and traceability checks on extracted DRHP data."""
    issues = []
    lo, hi = x.get("price_band_low"), x.get("price_band_high")
    if lo is not None and hi is not None and lo > hi:
        issues.append({"level": "error", "field": "price_band", "message": f"Lower band ({lo}) exceeds upper band ({hi})."})

    fresh, ofs, total = x.get("fresh_issue_cr"), x.get("ofs_cr"), x.get("issue_size_cr")
    if all(v is not None for v in (fresh, ofs, total)) and abs((fresh + ofs) - total) > max(1.0, 0.05 * total):
        issues.append({"level": "warning", "field": "issue_size_cr", "message": f"Fresh ({fresh}) + OFS ({ofs}) != total issue size ({total})."})

    sp = x.get("source_pages") or {}
    for key in ("price_band", "shares_post_issue_cr", "issue_size_cr"):
        if not sp.get(key):
            issues.append({"level": "warning", "field": key, "message": f"Missing source_page reference for {key}."})

    for row in x.get("financials") or []:
        yr = row.get("year", "?")
        rev, ebitda, pat = row.get("revenue_cr"), row.get("ebitda_cr"), row.get("pat_cr")
        if rev is not None and ebitda is not None and ebitda > rev:
            issues.append({"level": "warning", "field": f"financials.{yr}", "message": f"{yr}: EBITDA ({ebitda}) > Revenue ({rev})."})
        if ebitda is not None and pat is not None and pat > ebitda:
            issues.append({"level": "warning", "field": f"financials.{yr}", "message": f"{yr}: PAT ({pat}) > EBITDA ({ebitda})."})
        if not row.get("source_page"):
            issues.append({"level": "warning", "field": f"financials.{yr}.source_page", "message": f"{yr}: missing source_page."})
    return issues


def dcf(pat, shares, nd, g, wacc=0.12, tg=0.05, yrs=5):
    if shares is None or shares <= 0:
        raise ValueError("shares_post_issue_cr must be positive for DCF valuation.")
    if wacc <= tg:
        raise ValueError("WACC must be strictly greater than terminal growth rate.")
    f, pv = pat, 0.0
    for t in range(1, yrs + 1):
        f *= 1 + g
        pv += f / (1 + wacc) ** t
    tv = f * (1 + tg) / (wacc - tg) / (1 + wacc) ** yrs
    return round((pv + tv - (nd or 0)) / shares, 1)


def valuation(x, peer_pe):
    fin = [r for r in (x.get("financials") or []) if r.get("pat_cr") is not None]
    if not fin:
        raise ValueError("No financial rows with PAT found for valuation.")
    last = fin[-1]
    sh = x.get("shares_post_issue_cr")
    hi = x.get("price_band_high")
    if not sh or sh <= 0:
        raise ValueError("shares_post_issue_cr must be positive.")
    if not hi or hi <= 0:
        raise ValueError("price_band_high must be positive.")
    eps = last["pat_cr"] / sh
    waccs = [0.10, 0.11, 0.12, 0.13, 0.14]
    tgs = [0.03, 0.04, 0.05, 0.06]
    sensitivity = {
        f"{int(w * 100)}%": {
            f"{int(tg * 100)}%": dcf(last["pat_cr"], sh, x.get("net_debt_cr"), 0.12, wacc=w, tg=tg)
            for tg in tgs
        }
        for w in waccs
    }
    v = {
        "eps": round(eps, 2),
        "pe_at_upper_band": round(hi / eps, 1) if eps > 0 else None,
        "peer_pe": peer_pe,
        "implied_price_by_peer_pe": round(eps * peer_pe, 1),
        "dcf": {
            k: dcf(last["pat_cr"], sh, x.get("net_debt_cr"), g)
            for k, g in {"bear": 0.08, "base": 0.12, "bull": 0.16}.items()
        },
        "dcf_sensitivity": sensitivity,
    }
    v["verdict_hint"] = (
        "Subscribe" if v["dcf"]["base"] > hi * 1.1 else "Avoid" if v["dcf"]["base"] < hi * 0.9 else "Neutral"
    )
    return v


def workbook(x, v, path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Valuation"
    last = [r for r in x["financials"] if r.get("pat_cr") is not None][-1]
    for r in [
        ("Latest PAT (cr)", last["pat_cr"]),
        ("Shares post issue (cr)", x["shares_post_issue_cr"]),
        ("Peer P/E", v["peer_pe"]),
        ("Upper band", x["price_band_high"]),
        ("EPS", "=B1/B2"),
        ("Implied price (peer P/E)", "=B5*B3"),
        ("P/E at upper band", "=B4/B5"),
        ("Net debt (cr)", x.get("net_debt_cr") or 0),
        ("Base 5Y growth", 0.12),
    ]:
        ws.append(list(r))

    # DCF sensitivity matrix (WACC rows vs Terminal Growth columns) with live Excel formulas
    ws.append([])
    ws.append(["DCF Sensitivity (WACC vs Terminal Growth)"])
    tgs = [0.03, 0.04, 0.05, 0.06]
    ws.append(["WACC \\ Terminal g"] + tgs)
    header_row = ws.max_row
    for w in [0.10, 0.11, 0.12, 0.13, 0.14]:
        row_idx = ws.max_row + 1
        row_vals = [w]
        for idx in range(len(tgs)):
            col_let = chr(ord("B") + idx)
            w_ref = f"$A{row_idx}"
            tg_ref = f"{col_let}${header_row}"
            formula = (
                f"=($B$1*(1+$B$9)/(1+{w_ref})"
                f"+$B$1*((1+$B$9)^2)/((1+{w_ref})^2)"
                f"+$B$1*((1+$B$9)^3)/((1+{w_ref})^3)"
                f"+$B$1*((1+$B$9)^4)/((1+{w_ref})^4)"
                f"+$B$1*((1+$B$9)^5)/((1+{w_ref})^5)"
                f"+($B$1*((1+$B$9)^5)*(1+{tg_ref})/({w_ref}-{tg_ref}))/((1+{w_ref})^5)-$B$8)/$B$2"
            )
            row_vals.append(formula)
        ws.append(row_vals)

    ws2 = wb.create_sheet("Financials")
    ws2.append(["Year", "Revenue (cr)", "EBITDA (cr)", "PAT (cr)", "EBITDA Margin", "Source page"])
    for idx, r in enumerate(x["financials"], start=2):
        ws2.append([r["year"], r.get("revenue_cr"), r.get("ebitda_cr"), r.get("pat_cr"), f"=IF(B{idx}>0,C{idx}/B{idx},0)", r.get("source_page")])

    ws3 = wb.create_sheet("Sources & Validation")
    ws3.append(["Field", "Source page / Status", "Detail"])
    for k, p in (x.get("source_pages") or {}).items():
        ws3.append([k, f"p.{p}" if p else "missing", "Issue metadata"])
    for chk in x.get("validations") or []:
        ws3.append([chk["field"], chk["level"], chk["message"]])

    wb.save(path)


def _write_docx(path: Path, x: dict, v: dict, memo: str, cyber: list, status: str):
    d = Document()
    d.add_heading(f"IPO Note: {x.get('company', 'Target Company')}", 0)
    d.add_paragraph(f"Status: {status} | AI-generated draft. Requires analyst approval before use.")

    d.add_heading("1. Executive Summary", level=1)
    d.add_paragraph(x.get("business_summary") or "See extracted summary.")

    d.add_heading("2. Issue Snapshot", level=1)
    sp = x.get("source_pages") or {}
    snap_rows = [
        ("Price Band (INR)", f"{x.get('price_band_low')} - {x.get('price_band_high')}", sp.get("price_band")),
        ("Total Issue Size (INR cr)", str(x.get("issue_size_cr")), sp.get("issue_size_cr")),
        ("Fresh Issue (INR cr)", str(x.get("fresh_issue_cr")), sp.get("issue_size_cr")),
        ("Offer for Sale (INR cr)", str(x.get("ofs_cr")), sp.get("issue_size_cr")),
        ("Post-Issue Shares (cr)", str(x.get("shares_post_issue_cr")), sp.get("shares_post_issue_cr")),
        ("Net Debt (INR cr)", str(x.get("net_debt_cr")), sp.get("net_debt_cr")),
    ]
    t1 = d.add_table(rows=1, cols=3)
    t1.rows[0].cells[0].text, t1.rows[0].cells[1].text, t1.rows[0].cells[2].text = "Metric", "Value", "Source Page"
    for metric, val, pg in snap_rows:
        row = t1.add_row().cells
        row[0].text, row[1].text, row[2].text = metric, val, f"p.{pg}" if pg else "-"

    d.add_heading("3. Business & Promoters", level=1)
    proms = x.get("promoters") or []
    if proms:
        tp = d.add_table(rows=1, cols=4)
        tp.rows[0].cells[0].text, tp.rows[0].cells[1].text, tp.rows[0].cells[2].text, tp.rows[0].cells[3].text = "Promoter", "Role", "Pre-issue %", "Page"
        for pr in proms:
            row = tp.add_row().cells
            row[0].text = str(pr.get("name", ""))
            row[1].text = str(pr.get("role", ""))
            row[2].text = str(pr.get("pre_issue_pct", ""))
            row[3].text = f"p.{pr.get('source_page')}" if pr.get("source_page") else "-"
    else:
        d.add_paragraph("No promoter table extracted.")

    d.add_heading("4. Financial Performance", level=1)
    tf = d.add_table(rows=1, cols=5)
    tf.rows[0].cells[0].text, tf.rows[0].cells[1].text, tf.rows[0].cells[2].text, tf.rows[0].cells[3].text, tf.rows[0].cells[4].text = (
        "Year", "Revenue (cr)", "EBITDA (cr)", "PAT (cr)", "Page"
    )
    for r in x.get("financials") or []:
        row = tf.add_row().cells
        row[0].text = str(r.get("year", ""))
        row[1].text = str(r.get("revenue_cr", ""))
        row[2].text = str(r.get("ebitda_cr", ""))
        row[3].text = str(r.get("pat_cr", ""))
        row[4].text = f"p.{r.get('source_page')}" if r.get("source_page") else "-"

    d.add_heading("5. Peer Comparison & Valuation", level=1)
    d.add_paragraph(
        f"EPS: {v['eps']} | P/E at Upper Band: {v['pe_at_upper_band']}x | Peer P/E: {v['peer_pe']}x | "
        f"Peer-implied price: INR {v['implied_price_by_peer_pe']} | "
        f"DCF (Bear/Base/Bull): {v['dcf']['bear']} / {v['dcf']['base']} / {v['dcf']['bull']} | Hint: {v['verdict_hint']}"
    )

    d.add_heading("6. Analyst Narrative", level=1)
    for para in (memo or "").split("\n"):
        if para.strip():
            d.add_paragraph(para.replace("#", "").replace("**", ""))

    d.add_heading("7. Key Risks & Cyber / Third-Party Lens", level=1)
    for r in x.get("risks") or []:
        if isinstance(r, dict):
            d.add_paragraph(f"[{r.get('category', 'Risk')} | p.{r.get('source_page', '?')}] {r.get('risk', '')}", style="List Bullet")
        else:
            d.add_paragraph(str(r), style="List Bullet")
    if cyber:
        d.add_paragraph("Platform Cyber / Third-Party Signals:")
        for c in cyber:
            d.add_paragraph(json.dumps(c, default=str), style="List Bullet")
    else:
        d.add_paragraph("No active platform cyber or third-party phishing signals were recorded for this issuer at draft generation time.")

    d.add_heading("8. Source Index & Validation", level=1)
    for chk in x.get("validations") or []:
        d.add_paragraph(f"[{chk['level'].upper()}] {chk['field']}: {chk['message']}")
    if not (x.get("validations") or []):
        d.add_paragraph("All automated sanity checks passed.")

    d.save(path)


def _brand_matches_event(brand: str, ev: dict) -> bool:
    b = (brand or "").strip().lower()
    if not b:
        return False
    blob = json.dumps(ev, default=str).lower()
    if b in blob:
        return True
    b_compact = re.sub(r"[^a-z0-9]", "", b)
    blob_compact = re.sub(r"[^a-z0-9]", "", blob)
    if len(b_compact) >= 2 and b_compact in blob_compact:
        return True
    stop = {"ltd", "limited", "inc", "pvt", "bank", "india", "technologies", "tech", "corp"}
    tokens = [t for t in re.split(r"[^a-z0-9]+", b) if len(t) >= 2 and t not in stop]
    return any(t in blob for t in tokens)


def generate(name, data, peer_pe=25.0, brand="", initial_status="In Review"):
    pages = read_pages(name, data)
    issue_ctx = _select_pages(pages, ("price band", "issue size", "fresh issue", "offer for sale", "shares", "net debt", "objects", "company"))
    fin_ctx = _select_pages(pages, ("revenue", "ebitda", "profit", "pat", "restated", "fy", "financial", "crore", "lakh", "lakhs", "million"))
    prom_ctx = _select_pages(pages, ("promoter", "managing director", "shareholding", "board", "founder"))
    risk_ctx = _select_pages(pages, ("risk factor", "risks", "cyber", "litigation", "regulatory", "dependency", "compliance"))

    sys_ext = "You extract factual numbers from IPO offer documents. Never invent numbers. Always cite exact [p.N] source_page."
    x_issue = llm("ipo", sys_ext, f"{ISSUE_SCHEMA}\n\nPAGES:\n{issue_ctx}", as_json=True) or {}
    x_fin = llm("ipo", sys_ext, f"{FIN_SCHEMA}\n\nPAGES:\n{fin_ctx}", as_json=True) or {}
    x_prom = llm("ipo", sys_ext, f"{PROMOTER_SCHEMA}\n\nPAGES:\n{prom_ctx}", as_json=True) or {}
    x_risk = llm("ipo", sys_ext, f"{RISK_SCHEMA}\n\nPAGES:\n{risk_ctx}", as_json=True) or {}

    x = {
        **x_issue,
        "unit_note": x_fin.get("unit_note", "INR crore"),
        "financials": x_fin.get("financials") or x_issue.get("financials") or [],
        "promoters": x_prom.get("promoters") or [],
        "risks": x_risk.get("risks") or x_issue.get("risks") or [],
    }
    x, norm_notes = normalize_units(x)
    x["validations"] = norm_notes + validate_extracted(x)
    v = valuation(x, peer_pe)

    cyber = [e for e in recent_events(50) if _brand_matches_event(brand, e)][-5:]
    memo = llm(
        "ipo",
        "You are an equity research analyst drafting an IPO note. Use ONLY supplied facts; cite figures with [p.N]; "
        "include sections for Summary, Issue Snapshot, Business, Financials, Peer Comparison, Valuation, and Key Risks (including cyber and third-party risk).",
        json.dumps({"extracted": x, "valuation": v, "cyber_signals": cyber}),
    )

    nid = uuid.uuid4().hex[:8]
    status = initial_status if initial_status in VALID_STATUSES else "Draft"
    OUT.mkdir(exist_ok=True)
    _write_docx(OUT / f"{nid}.docx", x, v, memo, cyber, status)
    workbook(x, v, OUT / f"{nid}.xlsx")

    # Build source page snippets for side-by-side verification in UI
    cited_pages = {1}
    for pg in (x.get("source_pages") or {}).values():
        if isinstance(pg, int):
            cited_pages.add(pg)
    for lst_key in ("financials", "promoters", "risks"):
        for item in x.get(lst_key) or []:
            if isinstance(item, dict) and isinstance(item.get("source_page"), int):
                cited_pages.add(item["source_page"])
    pages_index = {str(p["page"]): p["text"][:1800] for p in pages if p["page"] in cited_pages or len(pages) <= 8}

    NOTES[nid] = {
        "id": nid,
        "status": status,
        "filename": name,
        "created_at": time.time(),
        "extracted": x,
        "valuation": v,
        "note": memo,
        "cyber_signals": cyber,
        "pages_index": pages_index,
        "comments": [],
        "audit_trail": [{"ts": time.time(), "action": "draft_created", "actor": "system", "status": status, "comment": ""}],
    }
    _save_drafts()
    audit("ipo", "draft_created", id=nid, status=status)
    return {**NOTES[nid], "docx": f"/files/{nid}.docx", "xlsx": f"/files/{nid}.xlsx"}


def transition(nid: str, new_status: str, actor: str, comment: str = "") -> dict:
    if nid not in NOTES:
        raise KeyError(nid)
    if new_status not in VALID_STATUSES:
        raise ValueError(f"Invalid status {new_status}")
    note = NOTES[nid]
    note["status"] = new_status
    note["reviewer"] = actor
    if comment:
        note.setdefault("comments", []).append({"ts": time.time(), "actor": actor, "status": new_status, "comment": comment})
    note.setdefault("audit_trail", []).append(
        {"ts": time.time(), "action": f"status_{new_status.lower().replace(' ', '_')}", "actor": actor, "status": new_status, "comment": comment}
    )
    _save_drafts()
    audit("ipo", f"status_{new_status.lower().replace(' ', '_')}", id=nid, reviewer=actor)
    return note


def approve(nid, reviewer, comment=""):
    transition(nid, "Approved", reviewer, comment)
    return "Approved"


def reject(nid, reviewer, comment=""):
    transition(nid, "Rejected", reviewer, comment)
    return "Rejected"


def submit_for_review(nid, analyst="analyst", comment=""):
    transition(nid, "In Review", analyst, comment)
    return "In Review"


def list_drafts():
    return [
        {
            "id": nid,
            "company": (n.get("extracted") or {}).get("company", "Untitled"),
            "status": n.get("status", "Draft"),
            "created_at": n.get("created_at"),
            "docx": f"/files/{nid}.docx",
            "xlsx": f"/files/{nid}.xlsx",
        }
        for nid, n in sorted(NOTES.items(), key=lambda kv: kv[1].get("created_at", 0), reverse=True)
    ]


_load_drafts()
