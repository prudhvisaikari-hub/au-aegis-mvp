"""Module 4: passive attack surface intelligence, CT/DNS inventory, SBOM/CVE supply-chain scoring, and tickets."""
import csv
import difflib
import importlib.metadata
import io
import ipaddress
import json
import re
from pathlib import Path
import dns.resolver
import requests
from bs4 import BeautifulSoup
from fastapi import HTTPException
from .brain import llm, publish, ROOT, OFFICIAL, is_gemini_configured, _model

HOMO = {"a": "4", "i": "1l", "l": "1i", "o": "0", "s": "5", "e": "3", "m": "rn"}
WORDS = ["kyc", "secure", "login", "update", "verify", "support"]
RISK_FORMULA_DOC = (
    "risk = round((0.40 * (cvss / 10) + 0.30 * epss + 0.15 * kev + 0.15 * internet_facing) * criticality * 100)"
)
_DOMAIN_RE = re.compile(r"^(?=.{3,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")

_UPLOADED_INVENTORY: list[dict] | None = None
_OFFICIAL_PAGE_CACHE: dict[str, tuple[str, str]] = {}


def validate_domain(domain: str) -> str:
    """Validate and normalize a public hostname; blocks schemes, paths, IPs, and localhost."""
    d = (domain or "").strip().lower().rstrip(".")
    if not _DOMAIN_RE.match(d) or d.endswith((".local", ".internal", ".localhost", ".arpa")):
        raise HTTPException(400, "Enter a valid public domain name (for example, aubank.in).")
    return d


def _is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
        return not (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        )
    except ValueError:
        return False


def permutations(domain):
    name, _, tld = domain.partition(".")
    out = set()
    for i in range(len(name)):
        out.add(name[:i] + name[i + 1 :] + "." + tld)
        out.add(name[:i] + name[i] * 2 + name[i + 1 :] + "." + tld)
        if i < len(name) - 1:
            out.add(name[:i] + name[i + 1] + name[i] + name[i + 2 :] + "." + tld)
        for r in HOMO.get(name[i], ""):
            out.add(name[:i] + r + name[i + 1 :] + "." + tld)
    for w in WORDS:
        out |= {f"{name}-{w}.{tld}", f"{name}{w}.{tld}"}
    for t in ["com", "co.in", "net", "org", "in"]:
        out.add(f"{name}.{t}")
    out.discard(domain)
    return sorted(out)


def resolves(d):
    try:
        res = dns.resolver.Resolver()
        res.lifetime = 1.5
        ans = res.resolve(d, "A")
        for rdata in ans:
            ip = str(rdata)
            if _is_public_ip(ip):
                return ip
    except Exception:
        return None
    return None


def dns_records(domain: str, lifetime: float = 1.5) -> dict:
    """Collect passive A, MX, NS, and TXT records for a domain."""
    res = dns.resolver.Resolver()
    res.lifetime = lifetime
    out = {}
    for rtype in ("A", "MX", "NS", "TXT"):
        try:
            ans = res.resolve(domain, rtype)
            out[rtype] = sorted(str(r).strip('"') for r in ans)[:10]
        except Exception:
            out[rtype] = []
    return out


def ct_subdomains(domain: str, timeout: float = 5.0, limit: int = 25) -> dict:
    """Query crt.sh certificate transparency JSON logs passively with graceful fallback."""
    url = f"https://crt.sh/?q=%.{domain}&output=json"
    try:
        resp = requests.get(url, timeout=timeout, headers={"User-Agent": "au-aegis-passive-ct/1.0"})
        if resp.status_code != 200:
            return {"subdomains": [], "ct_ok": False, "error": f"crt.sh returned HTTP {resp.status_code}"}
        rows = resp.json()
        subs = set()
        for row in rows:
            for name in str(row.get("name_value", "")).splitlines():
                clean = name.strip().lower().lstrip("*.")
                if clean == domain or clean.endswith("." + domain):
                    subs.add(clean)
        return {"subdomains": sorted(subs)[:limit], "ct_ok": True, "error": None}
    except Exception as exc:
        return {"subdomains": [], "ct_ok": False, "error": f"CT lookup unavailable: {type(exc).__name__}"}


def domain_inventory(domain: str, check_dns: bool = True, check_ct: bool = True) -> dict:
    """Passive subdomain & DNS record inventory for an owned/authorised domain."""
    d = validate_domain(domain)
    ct = ct_subdomains(d) if check_ct else {"subdomains": [], "ct_ok": False, "error": "CT disabled"}
    targets = [d] + [s for s in ct["subdomains"] if s != d][:8]
    records = []
    for host in targets:
        rec = dns_records(host) if check_dns else {"A": [], "MX": [], "NS": [], "TXT": []}
        records.append({"host": host, **rec})
    return {"domain": d, "ct": ct, "records": records}


def _safe_fetch_page(domain: str, timeout: float = 2.5) -> tuple[str, str]:
    """Fetch page title and snippet safely for public IPs only (no redirects, 64 KB cap)."""
    ip = resolves(domain)
    if not ip or not _is_public_ip(ip):
        return "", ""
    for scheme in ("https", "http"):
        try:
            resp = requests.get(
                f"{scheme}://{domain}/",
                timeout=timeout,
                allow_redirects=False,
                stream=True,
                headers={"User-Agent": "au-aegis-passive-check/1.0"},
            )
            if resp.status_code >= 400:
                continue
            raw = resp.raw.read(65536, decode_content=True)
            soup = BeautifulSoup(raw.decode("utf-8", "ignore"), "html.parser")
            for tag in soup(["script", "style"]):
                tag.decompose()
            title = (soup.title.get_text(" ", strip=True) if soup.title else "")[:160]
            text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))[:1200]
            return title, text
        except Exception:
            continue
    return "", ""


def _official_baseline(base_domain: str) -> tuple[str, str]:
    if base_domain in _OFFICIAL_PAGE_CACHE:
        return _OFFICIAL_PAGE_CACHE[base_domain]
    title, text = _safe_fetch_page(base_domain)
    if not text:
        title = "AU Small Finance Bank | Official Banking"
        text = "AU Bank savings account fixed deposit debit card KYC update mobile app official website"
    _OFFICIAL_PAGE_CACHE[base_domain] = (title, text)
    return title, text


def page_similarity(domain: str, base_domain: str, official_page: tuple[str, str] | None = None) -> dict:
    """Compare a live lookalike page's title and visible text against the official page."""
    off_title, off_text = official_page or _official_baseline(base_domain)
    cand_title, cand_text = _safe_fetch_page(domain)
    if not cand_title and not cand_text:
        return {"page_title": "", "page_similarity": 0.0}
    t_sim = difflib.SequenceMatcher(None, cand_title.lower(), off_title.lower()).ratio() if cand_title else 0.0
    b_sim = difflib.SequenceMatcher(None, cand_text.lower(), off_text.lower()).ratio() if cand_text else 0.0
    return {"page_title": cand_title, "page_similarity": round(0.5 * t_sim + 0.5 * b_sim, 2)}


def score(domain, base, live, page_sim: float = 0.0):
    sim = difflib.SequenceMatcher(None, domain.split(".")[0], base.split(".")[0]).ratio()
    kw = any(w in domain for w in WORDS)
    if page_sim > 0:
        val = 0.45 * sim + 0.25 * bool(live) + 0.15 * kw + 0.15 * page_sim
    else:
        val = 0.55 * sim + 0.30 * bool(live) + 0.15 * kw
    return round(min(1.0, val), 2)


def scan(base, check_dns=True, limit=40, check_page=True):
    """Only scan domains you own or are authorised to assess. Passive DNS and safe page checks only."""
    d_base = validate_domain(base)
    rows = []
    off_page = _official_baseline(d_base) if (check_dns and check_page) else None
    for d in permutations(d_base)[: limit * 3]:
        ip = resolves(d) if check_dns else None
        psim = page_similarity(d, d_base, official_page=off_page) if (ip and check_page) else {"page_title": "", "page_similarity": 0.0}
        rscore = score(d, d_base, bool(ip), psim["page_similarity"])
        rows.append(
            {
                "domain": d,
                "live": bool(ip),
                "ip": ip,
                "page_title": psim["page_title"],
                "page_similarity": psim["page_similarity"],
                "risk": rscore,
            }
        )
    rows.sort(key=lambda r: -r["risk"])
    for r in rows:
        if r["live"] and r["risk"] >= 0.6:
            publish("threat.phishing_domain_detected", {"domain": r["domain"], "risk": r["risk"], "source": "scan"})
    return rows[:limit]


def simulate(domain):
    d = validate_domain(domain)
    publish("threat.phishing_domain_detected", {"domain": d, "risk": 0.95, "source": "simulation"})


def intake_report(text):
    urls = re.findall(r"https?://[^\s<>\"')]+|\b(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}(?:/[^\s<>\"')]*)?", text)
    cleaned = []
    for raw in urls:
        u = raw.rstrip(".,;:!?)\"'")
        cleaned.append(u)
        publish("report.suspicious_sms", {"indicator": u})
    return cleaned


def _load_cve_catalog() -> dict[str, dict]:
    p = ROOT / "data" / "cve_catalog.json"
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    return {c["name"].lower(): c for c in data.get("components", [])}


def _score_item(item: dict) -> dict:
    cvss = float(item.get("cvss", 0.0))
    epss = float(item.get("epss", 0.0))
    kev = int(item.get("kev", 0))
    facing = int(item.get("internet_facing", 0))
    crit = float(item.get("criticality", 0.5))
    raw = (0.40 * (cvss / 10.0) + 0.30 * epss + 0.15 * kev + 0.15 * facing) * crit
    enriched = dict(item)
    enriched["risk"] = round(min(100.0, max(0.0, raw * 100)))
    enriched["risk_formula"] = RISK_FORMULA_DOC
    return enriched


def platform_dependencies() -> list[dict]:
    """Return AU Aegis's own AI, storage, and Python package dependencies as supply-chain assets."""
    catalog = _load_cve_catalog()
    deps = [
        {
            "asset": "AU Aegis Core",
            "vendor": "Google Gemini API",
            "fourth_party": "Google Cloud Infrastructure",
            "software": f"LLM ({'configured' if is_gemini_configured() else 'standby'})",
            "cve": "None (Managed API)",
            "cvss": 3.5,
            "epss": 0.02,
            "kev": 0,
            "internet_facing": 1,
            "criticality": 0.9,
            "category": "platform",
        },
        {
            "asset": "AU Aegis Voice ASR",
            "vendor": "Google Gemini Multimodal",
            "fourth_party": "Browser MediaRecorder / Telephony",
            "software": f"{_model()} audio",
            "cve": "None (Managed API)",
            "cvss": 3.0,
            "epss": 0.02,
            "kev": 0,
            "internet_facing": 1,
            "criticality": 0.8,
            "category": "platform",
        },
        {
            "asset": "AU Aegis Vector Store",
            "vendor": "Local Disk NPZ + KB",
            "fourth_party": "gemini-embedding-001",
            "software": "numpy + local KB cache",
            "cve": "None (Local)",
            "cvss": 2.0,
            "epss": 0.01,
            "kev": 0,
            "internet_facing": 0,
            "criticality": 0.7,
            "category": "platform",
        },
    ]
    for pkg in ("fastapi", "pypdf", "requests", "cryptography"):
        try:
            ver = importlib.metadata.version(pkg)
        except Exception:
            ver = "installed"
        match = catalog.get(pkg)
        affected = match and ver in match.get("affected_versions", [])
        deps.append(
            {
                "asset": "AU Aegis Python Runtime",
                "vendor": "PyPI Ecosystem",
                "fourth_party": "Upstream Maintainers",
                "software": f"{pkg} {ver}",
                "cve": match["cve"] if affected else "No known match in sample catalog",
                "cvss": match["cvss"] if affected else 2.5,
                "epss": match["epss"] if affected else 0.02,
                "kev": match["kev"] if affected else 0,
                "internet_facing": 1 if pkg in ("fastapi", "requests") else 0,
                "criticality": 0.7,
                "category": "platform",
            }
        )
    return deps


def import_cyclonedx(sbom: dict) -> list[dict]:
    """Parse a CycloneDX JSON SBOM, match against local sample CVE/KEV/EPSS catalog, and persist."""
    global _UPLOADED_INVENTORY
    if not isinstance(sbom, dict) or "components" not in sbom:
        raise HTTPException(400, "Invalid CycloneDX SBOM: expected JSON object with a 'components' array.")
    catalog = _load_cve_catalog()
    parsed = []
    root_asset = (sbom.get("metadata") or {}).get("component", {}).get("name") or "Imported Application"
    for comp in sbom.get("components") or []:
        name = str(comp.get("name") or "").strip()
        if not name:
            continue
        ver = str(comp.get("version") or "unknown").strip()
        props = {p.get("name", ""): p.get("value", "") for p in comp.get("properties") or [] if isinstance(p, dict)}
        supplier = (comp.get("supplier") or {}).get("name") or comp.get("publisher") or "Third-party OSS"
        match = catalog.get(name.lower())
        is_hit = bool(match and (not match.get("affected_versions") or ver in match["affected_versions"] or ver == "unknown"))
        parsed.append(
            {
                "asset": props.get("asset") or root_asset,
                "vendor": supplier,
                "fourth_party": props.get("fourth_party") or "Upstream Package Registry",
                "software": f"{name} {ver}".strip(),
                "cve": match["cve"] if is_hit else "None in sample catalog",
                "cvss": match["cvss"] if is_hit else 2.0,
                "epss": match["epss"] if is_hit else 0.01,
                "kev": match["kev"] if is_hit else 0,
                "internet_facing": int(str(props.get("internet_facing", "1")) in ("1", "true", "yes")),
                "criticality": float(props.get("criticality", 0.8)),
                "category": "sbom",
            }
        )
    if not parsed:
        raise HTTPException(400, "CycloneDX SBOM contained no valid components.")
    _UPLOADED_INVENTORY = parsed
    out_dir = ROOT / "outputs"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "sbom_inventory.json").write_text(json.dumps(parsed, indent=2), encoding="utf-8")
    return supply_chain()


def reset_sbom():
    global _UPLOADED_INVENTORY
    _UPLOADED_INVENTORY = None
    p = ROOT / "outputs" / "sbom_inventory.json"
    if p.exists():
        p.unlink()


def supply_chain(include_platform: bool = True):
    global _UPLOADED_INVENTORY
    if _UPLOADED_INVENTORY is None and (ROOT / "outputs" / "sbom_inventory.json").exists():
        try:
            _UPLOADED_INVENTORY = json.loads((ROOT / "outputs" / "sbom_inventory.json").read_text(encoding="utf-8"))
        except Exception:
            _UPLOADED_INVENTORY = None
    base_items = list(_UPLOADED_INVENTORY) if _UPLOADED_INVENTORY is not None else json.loads(
        (ROOT / "data" / "vendors.json").read_text(encoding="utf-8")
    )
    for item in base_items:
        item.setdefault("category", "vendor")
        item.setdefault("fourth_party", "Upstream Dependency")
    all_items = base_items + (platform_dependencies() if include_platform else [])
    scored = [_score_item(i) for i in all_items]
    return sorted(scored, key=lambda i: -i["risk"])


def supply_chain_graph() -> dict:
    """Build asset -> software -> CVE and asset -> vendor -> fourth_party graph nodes and edges."""
    items = supply_chain(include_platform=True)
    nodes = {}
    edges = []

    def add_node(nid, label, kind, risk=0):
        if nid not in nodes:
            nodes[nid] = {"id": nid, "label": label, "kind": kind, "risk": risk}
        else:
            nodes[nid]["risk"] = max(nodes[nid]["risk"], risk)

    def add_edge(src, dst, rel):
        edge = {"from": src, "to": dst, "rel": rel}
        if edge not in edges:
            edges.append(edge)

    for it in items:
        r = it["risk"]
        a_id = f"asset:{it['asset']}"
        v_id = f"vendor:{it['vendor']}"
        fp_id = f"fourth:{it.get('fourth_party', 'Upstream')}"
        sw_id = f"sw:{it['software']}"
        cve_id = f"cve:{it['cve']}"

        add_node(a_id, it["asset"], "asset", r)
        add_node(v_id, it["vendor"], "vendor", r)
        add_node(fp_id, it.get("fourth_party", "Upstream"), "fourth_party", r)
        add_node(sw_id, it["software"], "software", r)
        add_node(cve_id, it["cve"], "cve", r)

        add_edge(a_id, v_id, "uses_vendor")
        add_edge(v_id, fp_id, "depends_on")
        add_edge(a_id, sw_id, "runs")
        add_edge(sw_id, cve_id, "has_finding")

    return {"nodes": list(nodes.values()), "edges": edges, "formula": RISK_FORMULA_DOC}


def _fallback_tickets(items: list[dict]) -> list[dict]:
    out = []
    for idx, it in enumerate(items[:5], start=1):
        r = it.get("risk", 0)
        prio = "P1" if r >= 75 else "P2" if r >= 45 else "P3"
        out.append(
            {
                "id": f"SEC-{idx:03d}",
                "title": f"Remediate {it.get('cve')} on {it.get('asset')}",
                "asset": it.get("asset"),
                "vendor": it.get("vendor"),
                "cve": it.get("cve"),
                "priority": prio,
                "risk": r,
                "impact": f"Risk score {r}/100 (CVSS {it.get('cvss')}, EPSS {it.get('epss')}, KEV {it.get('kev')}).",
                "steps": [
                    f"Upgrade or patch {it.get('software')} via {it.get('vendor')}.",
                    "Verify compensating WAF/network egress controls while patching.",
                    "Re-scan SBOM and close ticket after verification.",
                ],
                "owner": "SecOps & Platform Engineering",
            }
        )
    return out


def tickets(items: list[dict]) -> list[dict]:
    top = [i for i in items if "None" not in str(i.get("cve", ""))][:5] or items[:5]
    if is_gemini_configured():
        try:
            p = (
                "Return JSON array of remediation tickets with keys "
                '["id","title","asset","vendor","cve","priority","risk","impact","steps","owner"] '
                "where steps is a list of strings and priority is P1/P2/P3:\n"
                + json.dumps(top)
            )
            res = llm("secintel", "You are a security analyst. Output valid JSON array only.", p, as_json=True)
            if isinstance(res, list) and res and isinstance(res[0], dict):
                return res
        except Exception:
            pass
    return _fallback_tickets(top)


def tickets_to_csv(ticket_list: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=["id", "title", "asset", "vendor", "cve", "priority", "risk", "impact", "steps", "owner"],
    )
    writer.writeheader()
    for t in ticket_list:
        row = dict(t)
        if isinstance(row.get("steps"), list):
            row["steps"] = " | ".join(row["steps"])
        writer.writerow({k: row.get(k, "") for k in writer.fieldnames})
    return buf.getvalue()
