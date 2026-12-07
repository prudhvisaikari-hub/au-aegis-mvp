"""Crawl public pages into data/kb/*.md safely (SSRF-guarded).

Usage: python scripts/crawl.py https://www.aubank.in/ 40
"""
import ipaddress
import re
import socket
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

MAX_BYTES = 2 * 1024 * 1024


def _is_public_host(hostname: str) -> bool:
    if not hostname or hostname in ("localhost",) or hostname.endswith((".local", ".internal")):
        return False
    try:
        for info in socket.getaddrinfo(hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return True
    except Exception:
        return False


def main():
    if len(sys.argv) < 2:
        print("Usage: python scripts/crawl.py <start_url> [limit]")
        sys.exit(1)
    start = sys.argv[1]
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 30
    parsed = urlparse(start)
    if parsed.scheme not in ("http", "https") or not _is_public_host(parsed.hostname or ""):
        raise ValueError(f"Refusing non-public or invalid start URL: {start}")

    host, seen, todo = parsed.netloc, set(), [start]
    out = Path(__file__).resolve().parent.parent / "data" / "kb"
    out.mkdir(parents=True, exist_ok=True)

    while todo and len(seen) < limit:
        u = todo.pop(0)
        if u in seen:
            continue
        p = urlparse(u)
        if p.scheme not in ("http", "https") or p.netloc != host or not _is_public_host(p.hostname or ""):
            continue
        seen.add(u)
        try:
            resp = requests.get(
                u,
                timeout=10,
                allow_redirects=False,
                stream=True,
                headers={"User-Agent": "aegis-kb-bot/1.0"},
            )
            if resp.status_code >= 400:
                continue
            raw = resp.raw.read(MAX_BYTES, decode_content=True)
            h = raw.decode("utf-8", "ignore")
        except Exception:
            continue

        s = BeautifulSoup(h, "html.parser")
        for t in s(["script", "style", "nav", "footer"]):
            t.decompose()
        md = "\n".join(
            ("## " if t.name in ("h1", "h2", "h3") else "") + t.get_text(" ", strip=True)
            for t in s.find_all(["h1", "h2", "h3", "p", "li"])
            if t.get_text(strip=True)
        )
        fname = re.sub(r"\W+", "_", u)[:80] + ".md"
        (out / fname).write_text(f"# Source: {u}\n\n{md}", encoding="utf-8")
        for a in s.find_all("a", href=True):
            nxt = urljoin(u, a["href"]).split("#")[0]
            np = urlparse(nxt)
            if np.scheme in ("http", "https") and np.netloc == host and nxt not in seen:
                todo.append(nxt)
    print("pages:", len(seen))


if __name__ == "__main__":
    main()
