"""
Screener.in session manager — auto-login with email/password.

Add to .env:
    SCREENER_EMAIL=your@email.com
    SCREENER_PASSWORD=yourpassword

The session is cached in memory and refreshed automatically when it expires
(Screener sessions typically last 2 weeks). No manual cookie copying needed.

Usage anywhere in the codebase:
    from api.screener_session import screener_get, screener_session

    # Simple GET with auto-auth:
    html = screener_get("https://www.screener.in/company/MM/")

    # Or get the httpx.Client directly:
    client = screener_session()
    resp = client.get("https://www.screener.in/company/MM/")
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from typing import Optional

import httpx
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

log = logging.getLogger(__name__)

_BASE    = "https://www.screener.in"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept":          "text/html,application/xhtml+xml,*/*;q=0.9",
    "Accept-Language": "en-IN,en;q=0.9",
    "Referer":         "https://www.screener.in/",
}

_client:     Optional[httpx.Client] = None
_client_ts:  float = 0.0
_SESSION_TTL = 12 * 3600   # re-login every 12 hours
_lock = threading.Lock()


def _do_login() -> httpx.Client:
    """Create a fresh httpx.Client and log in to Screener.in."""
    email    = os.getenv("SCREENER_EMAIL", "").strip()
    password = os.getenv("SCREENER_PASSWORD", "").strip()

    if not email or not password:
        raise RuntimeError(
            "SCREENER_EMAIL and SCREENER_PASSWORD must be set in .env to use Screener.in"
        )

    client = httpx.Client(headers=_HEADERS, follow_redirects=True, timeout=20)

    # Step 1: GET login page → pick up CSRF cookie
    r = client.get(f"{_BASE}/login/")
    if r.status_code != 200:
        raise RuntimeError(f"Screener login page returned {r.status_code}")

    csrf = client.cookies.get("csrftoken", "")
    if not csrf:
        m = re.search(r'name=["\']csrfmiddlewaretoken["\'].*?value=["\']([^"\']+)["\']', r.text)
        csrf = m.group(1) if m else ""
    if not csrf:
        raise RuntimeError("Could not extract CSRF token from Screener login page")

    # Step 2: POST credentials
    login_resp = client.post(
        f"{_BASE}/login/",
        data={
            "csrfmiddlewaretoken": csrf,
            "username":            email,
            "password":            password,
            "next":                "/",
        },
        headers={**_HEADERS, "Referer": f"{_BASE}/login/"},
    )

    # Check if login succeeded: session cookie present + not redirected back to /login/
    session_id = client.cookies.get("sessionid", "")
    if not session_id or "/login/" in str(login_resp.url):
        raise RuntimeError(
            "Screener login failed — check SCREENER_EMAIL / SCREENER_PASSWORD in .env"
        )

    log.info("Screener.in login successful (session: %s...)", session_id[:8])
    return client


def screener_session() -> httpx.Client:
    """
    Return a logged-in httpx.Client for Screener.in.
    Auto-refreshes the session every 12 hours or on 403/401.
    """
    global _client, _client_ts
    with _lock:
        if _client is None or (time.time() - _client_ts) > _SESSION_TTL:
            if _client:
                try:
                    _client.close()
                except Exception:
                    pass
            _client    = _do_login()
            _client_ts = time.time()
        return _client


def screener_get(url: str, retries: int = 2) -> Optional[str]:
    """
    GET a Screener.in URL and return HTML. Auto-retries with fresh login on 403.
    Returns None on failure.
    """
    global _client_ts
    for attempt in range(retries + 1):
        try:
            r = screener_session().get(url, timeout=20)
            if r.status_code == 200:
                return r.text
            if r.status_code in (401, 403):
                log.warning("Screener session expired (HTTP %d) — re-logging in", r.status_code)
                with _lock:
                    _client_ts = 0   # force fresh login on next call
                time.sleep(1)
                continue
            if r.status_code == 429:   # rate-limited — cool down before retrying
                if attempt < retries:
                    wait = 20 * (attempt + 1)
                    log.warning("Screener 429 (rate-limited) — backing off %ds", wait)
                    time.sleep(wait)
                    continue
                return None
            log.warning("Screener GET %s returned %d", url, r.status_code)
            return None
        except Exception as exc:
            if attempt < retries:
                time.sleep(2)
            else:
                log.warning("Screener GET %s failed: %s", url, exc)
    return None


def _screener_slug(symbol: str) -> str:
    """Convert NSE symbol to Screener.in URL slug."""
    SLUG_MAP = {
        "MM":         "M%26M",
        "M&M":        "M%26M",
        "M&MFIN":     "M%26MFIN",
        "L&TFH":      "L%26TFH",
        "L&T":        "LT",
    }
    return SLUG_MAP.get(symbol.upper(), symbol.upper())


def screener_announcements(symbol: str, limit: int = 30) -> list[dict]:
    """
    Scrape Screener.in announcements for a stock symbol.
    Announcements appear on the company consolidated page — linked to BSE PDFs.
    Returns list of dicts with keys: title, url, date, summary.
    """
    slug = _screener_slug(symbol)
    html = screener_get(f"{_BASE}/company/{slug}/consolidated/")
    if not html:
        return []

    items = []
    # Screener structure (from page inspection):
    # <li class="overflow-wrap-anywhere">
    #   <a href="https://www.bseindia.com/stockinfo/AnnPdfOpen.aspx?...">
    #     Title text
    #     <div class="ink-600 smaller">15h - Summary text.</div>
    #   </a>
    # </li>
    li_blocks = re.findall(
        r'<li[^>]*class="[^"]*overflow-wrap-anywhere[^"]*"[^>]*>(.*?)</li>',
        html, re.DOTALL | re.IGNORECASE
    )
    for block in li_blocks[:limit]:
        # Extract BSE/NSE PDF URL
        url_m = re.search(
            r'href="(https://(?:www\.bseindia\.com|nsearchives\.nseindia\.com)[^"]+)"',
            block, re.IGNORECASE
        )
        if not url_m:
            continue
        href = url_m.group(1)

        # Extract title — text directly inside <a> before the <div>
        a_content = re.search(r'<a[^>]+>(.*?)</a>', block, re.DOTALL)
        if not a_content:
            continue
        inner = a_content.group(1)

        # Title is the text before the <div class="ink-600...">
        title_part = re.split(r'<div', inner)[0]
        title = re.sub(r'<[^>]+>', '', title_part)
        title = re.sub(r'\s+', ' ', title).strip()
        if not title or len(title) < 5:
            continue

        # Summary/age is inside the <div class="ink-600 smaller">
        div_m = re.search(r'<div[^>]*ink-600[^>]*>(.*?)</div>', inner, re.DOTALL)
        age_summary = re.sub(r'<[^>]+>', '', div_m.group(1)).strip() if div_m else ""

        # Parse age prefix: "15h - Summary" or "2d - Summary" or just summary
        date_str = ""
        summary  = age_summary
        age_m = re.match(r'^(\d+)(h|d)\s*[-–]\s*(.*)', age_summary, re.DOTALL)
        if age_m:
            n, unit, rest = int(age_m.group(1)), age_m.group(2), age_m.group(3).strip()
            from datetime import datetime, timedelta
            delta = timedelta(hours=n) if unit == 'h' else timedelta(days=n)
            date_str = (datetime.utcnow() - delta).strftime("%d %b %Y")
            summary  = rest
        else:
            # "3 Jun 2026 - Summary"
            date_pref = re.match(r'^(\d{1,2}\s+\w+\s+\d{4})\s*[-–]\s*(.*)', age_summary, re.DOTALL)
            if date_pref:
                date_str = date_pref.group(1)
                summary  = date_pref.group(2).strip()

        items.append({
            "title":   title[:200],
            "url":     href,
            "date":    date_str,
            "summary": re.sub(r'\s+', ' ', summary).strip()[:300],
        })

    return items


def screener_company_page(symbol: str) -> Optional[str]:
    """Return raw HTML of the Screener.in company page for a symbol."""
    return screener_get(f"{_BASE}/company/{symbol.upper()}/")


if __name__ == "__main__":
    # Quick test — run: python3 -m api.screener_session
    logging.basicConfig(level=logging.INFO)
    print("Testing Screener.in auto-login...")
    try:
        client = screener_session()
        print(f"Session cookies: { {k: v[:10]+'...' for k,v in client.cookies.items()} }")
        anns = screener_announcements("MM")
        print(f"MM announcements: {len(anns)} found")
        for a in anns[:3]:
            print(f"  [{a['date']}] {a['title'][:80]}")
    except RuntimeError as e:
        print(f"ERROR: {e}")
        print("Add SCREENER_EMAIL and SCREENER_PASSWORD to your .env file.")
