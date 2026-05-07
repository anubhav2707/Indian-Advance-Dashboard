"""
Portfolio parser — accepts Excel/CSV uploads (Zerodha, Upstox, Groww, Angel,
generic formats) and Upstox API holdings; normalizes to a common Position list.

Robust column-name fuzzy matching:
  - Symbol: tradingsymbol, symbol, instrument, scrip, security
  - Quantity: qty, quantity, shares, holdings, qty_t1, total_qty
  - Avg Price: avg_price, avg_cost, average_price, buy_avg_price, cost_price
  - LTP: ltp, last_price, current_price, market_price, cmp, close

Normalizes symbol case + strips common prefixes (NSE:, BSE:).
Looks up sector + LTP fallback from `companies` table when not provided.
"""

from __future__ import annotations

import io
import logging
import os
import re
import sqlite3
from dataclasses import dataclass, asdict, field
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "company_intel.db")


# ──────────────────────────────────────────────────────────────────────────────
@dataclass
class Position:
    symbol:      str
    quantity:    float
    avg_price:   float
    ltp:         Optional[float]    = None
    sector:      Optional[str]      = None
    invested_cr: Optional[float]    = None
    current_cr:  Optional[float]    = None
    pnl_cr:      Optional[float]    = None
    notes:       Optional[str]      = None
    raw:         Dict[str, Any]     = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d.pop("raw", None)
        return d


# ──────────────────────────────────────────────────────────────────────────────
# Column mapping
# ──────────────────────────────────────────────────────────────────────────────
COLUMN_MAP = {
    "symbol": [
        "tradingsymbol", "trading_symbol", "symbol", "instrument", "scrip",
        "security", "stock", "name", "company", "ticker",
    ],
    "quantity": [
        "qty", "quantity", "shares", "holdings", "qty_t1", "total_qty",
        "available_qty", "demat_qty", "free_qty", "total_quantity", "no_of_shares",
        "balance",
    ],
    "avg_price": [
        "avg_price", "avg_cost", "average_price", "buy_avg_price", "cost_price",
        "average_cost", "buy_price", "purchase_price", "avg_buy_price", "avgcost",
        "cost_avg",
    ],
    "ltp": [
        "ltp", "last_price", "current_price", "market_price", "cmp", "close",
        "current_market_price", "lastprice", "previous_close",
    ],
}


def _norm_col(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")


def _resolve_col(headers: List[str], variants: List[str]) -> Optional[str]:
    """Find which actual header maps to one of the canonical variants."""
    norm_to_orig = {_norm_col(h): h for h in headers}
    for v in variants:
        if v in norm_to_orig:
            return norm_to_orig[v]
    # partial match
    for normed, orig in norm_to_orig.items():
        for v in variants:
            if v in normed or normed in v:
                return orig
    return None


# ──────────────────────────────────────────────────────────────────────────────
# Symbol normalization
# ──────────────────────────────────────────────────────────────────────────────
EXCHANGE_PREFIX_RE = re.compile(r"^(?:NSE|BSE)[:\-_/]\s*", re.I)
SUFFIX_RE = re.compile(r"\.(?:NS|BO|NSE|BSE)$", re.I)


def _clean_symbol(raw: str) -> str:
    if not raw:
        return ""
    s = str(raw).strip().upper()
    s = EXCHANGE_PREFIX_RE.sub("", s)
    s = SUFFIX_RE.sub("", s)
    s = s.strip("-_:.")
    return s


# Lookup table: company name → symbol (from companies table)
_NAME_TO_SYMBOL_CACHE: Optional[Dict[str, str]] = None


def _build_name_index() -> Dict[str, str]:
    global _NAME_TO_SYMBOL_CACHE
    if _NAME_TO_SYMBOL_CACHE is not None:
        return _NAME_TO_SYMBOL_CACHE
    idx: Dict[str, str] = {}
    try:
        with sqlite3.connect(DB_PATH) as c:
            for sym, name in c.execute("SELECT symbol, name FROM companies").fetchall():
                if name:
                    idx[name.lower().strip()] = sym
                    # also strip common suffixes
                    cleaned = re.sub(
                        r"\b(?:limited|ltd|industries|corporation|company|co)\b",
                        "", name.lower()).strip()
                    cleaned = re.sub(r"\s+", " ", cleaned)
                    if cleaned and cleaned not in idx:
                        idx[cleaned] = sym
                idx[sym.lower()] = sym
    except Exception:
        pass
    _NAME_TO_SYMBOL_CACHE = idx
    return idx


def resolve_to_symbol(raw: str) -> Optional[str]:
    if not raw:
        return None
    cleaned = _clean_symbol(raw)
    if not cleaned:
        return None
    idx = _build_name_index()
    if cleaned.lower() in idx:
        return idx[cleaned.lower()]
    # If looks like a ticker (all caps, 3-12 alpha), trust it
    if 3 <= len(cleaned) <= 12 and cleaned.isalpha():
        return cleaned
    return None


# ──────────────────────────────────────────────────────────────────────────────
# Sector enrichment
# ──────────────────────────────────────────────────────────────────────────────
def enrich_sector_and_ltp(positions: List[Position]) -> None:
    """Fill missing sector + LTP from `companies` table where available."""
    if not positions:
        return
    syms = [p.symbol for p in positions if p.symbol]
    placeholders = ",".join(["?"] * len(syms))
    try:
        with sqlite3.connect(DB_PATH) as c:
            rows = c.execute(
                f"SELECT symbol, sector, cmp FROM companies WHERE symbol IN ({placeholders})",
                syms).fetchall()
        meta = {r[0]: {"sector": r[1], "cmp": r[2]} for r in rows}
        for p in positions:
            m = meta.get(p.symbol)
            if not m:
                continue
            if not p.sector and m.get("sector"):
                p.sector = m["sector"]
            if (p.ltp is None or p.ltp == 0) and m.get("cmp"):
                p.ltp = float(m["cmp"])
    except Exception as e:
        logger.warning("sector enrichment failed: %s", e)


def _compute_derived(p: Position) -> None:
    """Compute invested_cr / current_cr / pnl_cr from inputs."""
    inv = (p.quantity or 0) * (p.avg_price or 0)
    p.invested_cr = round(inv / 1e7, 4) if inv else 0
    if p.ltp and p.quantity:
        cur = p.quantity * p.ltp
        p.current_cr = round(cur / 1e7, 4)
        p.pnl_cr     = round((cur - inv) / 1e7, 4)


# ──────────────────────────────────────────────────────────────────────────────
# Excel / CSV parser
# ──────────────────────────────────────────────────────────────────────────────
def parse_excel_or_csv(file_bytes: bytes, filename: str = "") -> Dict[str, Any]:
    """Returns {positions: [...], unmatched: [...], headers_used: {...}, ...}"""
    try:
        import pandas as pd
    except ImportError:
        return {"error": "pandas not installed", "positions": [], "unmatched": []}

    is_csv = filename.lower().endswith(".csv")
    df = None
    sheet_used = None

    try:
        if is_csv:
            df = pd.read_csv(io.BytesIO(file_bytes))
        else:
            xl = pd.ExcelFile(io.BytesIO(file_bytes))
            # Pick the sheet with most "holding-like" rows
            best = None
            best_score = -1
            for sn in xl.sheet_names:
                try:
                    candidate = xl.parse(sn)
                except Exception:
                    continue
                if candidate.empty:
                    continue
                cols = [_norm_col(c) for c in candidate.columns]
                score = 0
                for canonical, vlist in COLUMN_MAP.items():
                    if any(v in cols for v in vlist):
                        score += 1
                if score > best_score:
                    best_score = score
                    best = candidate
                    sheet_used = sn
            df = best
    except Exception as e:
        return {"error": f"Could not read file: {e}", "positions": [], "unmatched": []}

    if df is None or df.empty:
        return {"error": "No data found", "positions": [], "unmatched": []}

    # Try with current header. If no symbol column detected, try header=row1, row2 etc.
    headers = list(df.columns)
    sym_col = _resolve_col(headers, COLUMN_MAP["symbol"])
    if not sym_col and not is_csv:
        # Try alternate header rows (broker exports often have a title block)
        try:
            xl = pd.ExcelFile(io.BytesIO(file_bytes))
            for skip in [1, 2, 3, 4, 5]:
                test = xl.parse(sheet_used or xl.sheet_names[0], skiprows=skip)
                if test.empty:
                    continue
                test_headers = list(test.columns)
                if _resolve_col(test_headers, COLUMN_MAP["symbol"]):
                    df = test
                    headers = test_headers
                    sym_col = _resolve_col(headers, COLUMN_MAP["symbol"])
                    break
        except Exception:
            pass

    if not sym_col:
        return {"error": "Could not identify a symbol column. Check that one of these names appears: "
                          + ", ".join(COLUMN_MAP["symbol"][:6]),
                "positions": [], "unmatched": [],
                "available_columns": [str(h) for h in headers]}

    qty_col   = _resolve_col(headers, COLUMN_MAP["quantity"])
    avg_col   = _resolve_col(headers, COLUMN_MAP["avg_price"])
    ltp_col   = _resolve_col(headers, COLUMN_MAP["ltp"])
    headers_used = {"symbol": sym_col, "quantity": qty_col,
                    "avg_price": avg_col, "ltp": ltp_col,
                    "sheet_used": sheet_used}

    positions: List[Position] = []
    unmatched: List[Dict[str, Any]] = []

    for idx, row in df.iterrows():
        try:
            raw_sym = row.get(sym_col) if sym_col else None
            if raw_sym is None or (isinstance(raw_sym, float) and str(raw_sym) == "nan"):
                continue
            symbol = resolve_to_symbol(str(raw_sym))
            if not symbol:
                unmatched.append({"row": int(idx) + 1, "raw_symbol": str(raw_sym),
                                  "reason": "could not resolve to NSE ticker"})
                continue
            try:
                qty = float(str(row.get(qty_col, 0)).replace(",", "")) if qty_col else 0
            except Exception:
                qty = 0
            if qty <= 0:
                continue
            try:
                avg = float(str(row.get(avg_col, 0)).replace(",", "")) if avg_col else 0
            except Exception:
                avg = 0
            ltp = None
            if ltp_col:
                try:
                    ltp = float(str(row.get(ltp_col, 0)).replace(",", ""))
                except Exception:
                    ltp = None
            p = Position(symbol=symbol, quantity=qty, avg_price=avg, ltp=ltp,
                         raw={str(k): str(v) for k, v in row.items() if v is not None})
            positions.append(p)
        except Exception as e:
            unmatched.append({"row": int(idx) + 1, "reason": f"parse error: {e}"})

    enrich_sector_and_ltp(positions)
    for p in positions:
        _compute_derived(p)

    return {
        "positions":     [p.to_dict() for p in positions],
        "unmatched":     unmatched,
        "headers_used":  headers_used,
        "row_count":     len(df),
        "matched_count": len(positions),
    }


# ──────────────────────────────────────────────────────────────────────────────
# Upstox holdings fetcher
# ──────────────────────────────────────────────────────────────────────────────
def _get_upstox_token() -> Optional[str]:
    """Fetch the in-memory Upstox access token from live_feed module."""
    try:
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "routers"))
        import live_feed  # type: ignore
        # live_feed.py stores it as `_token` (module-level singleton)
        for attr in ("_token", "_ACCESS_TOKEN", "ACCESS_TOKEN"):
            v = getattr(live_feed, attr, None)
            if v:
                return v
    except Exception:
        pass
    return os.getenv("UPSTOX_ACCESS_TOKEN", "") or None


def fetch_upstox_holdings() -> Dict[str, Any]:
    token = _get_upstox_token()
    if not token:
        return {"error": "No Upstox access token. Set it via Live Feed page first.",
                "positions": [], "unmatched": []}

    url = "https://api.upstox.com/v2/portfolio/long-term-holdings"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    try:
        r = httpx.get(url, headers=headers, timeout=20)
    except Exception as e:
        return {"error": f"Network error: {e}", "positions": [], "unmatched": []}

    if r.status_code != 200:
        return {"error": f"Upstox API returned {r.status_code}: {r.text[:200]}",
                "positions": [], "unmatched": []}

    body = r.json() or {}
    raw_positions = body.get("data") or []

    positions: List[Position] = []
    unmatched: List[Dict[str, Any]] = []

    for h in raw_positions:
        # Upstox v2 holdings response fields
        ts = h.get("trading_symbol") or h.get("tradingsymbol") or ""
        sym = resolve_to_symbol(ts)
        if not sym:
            unmatched.append({"raw_symbol": ts, "reason": "could not resolve"})
            continue
        qty = float(h.get("quantity") or 0)
        if qty <= 0:
            continue
        p = Position(
            symbol=sym, quantity=qty,
            avg_price=float(h.get("average_price") or 0),
            ltp=float(h.get("last_price") or 0) or None,
            raw=h,
        )
        positions.append(p)

    enrich_sector_and_ltp(positions)
    for p in positions:
        _compute_derived(p)

    return {
        "positions":     [p.to_dict() for p in positions],
        "unmatched":     unmatched,
        "matched_count": len(positions),
        "source":        "upstox",
    }


# ──────────────────────────────────────────────────────────────────────────────
# DB persistence
# ──────────────────────────────────────────────────────────────────────────────
def save_portfolio(name: str, positions: List[Dict[str, Any]],
                   source: str = "manual") -> int:
    """Insert portfolio + positions; return portfolio_id."""
    total_value = sum((p.get("current_cr") or p.get("invested_cr") or 0) for p in positions)
    with sqlite3.connect(DB_PATH) as c:
        cur = c.execute(
            "INSERT INTO portfolios (name, source, total_value_cr, position_count) "
            "VALUES (?, ?, ?, ?)",
            (name, source, round(total_value, 4), len(positions)))
        pid = cur.lastrowid
        for p in positions:
            c.execute("""
                INSERT INTO portfolio_positions
                  (portfolio_id, symbol, quantity, avg_price, ltp,
                   invested_cr, current_cr, pnl_cr, sector, notes)
                VALUES (?,?,?,?,?,?,?,?,?,?)
            """, (pid, p["symbol"], p.get("quantity"), p.get("avg_price"),
                  p.get("ltp"), p.get("invested_cr"), p.get("current_cr"),
                  p.get("pnl_cr"), p.get("sector"), p.get("notes")))
    return pid


def load_portfolio(pid: int) -> Dict[str, Any]:
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        meta = c.execute(
            "SELECT * FROM portfolios WHERE id=?", (pid,)).fetchone()
        if not meta:
            return {"error": "Portfolio not found"}
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM portfolio_positions WHERE portfolio_id=?", (pid,)).fetchall()]
    return {**dict(meta), "positions": rows}


def list_portfolios() -> List[Dict[str, Any]]:
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM portfolios ORDER BY created_at DESC").fetchall()]
    return rows


def delete_portfolio(pid: int) -> bool:
    with sqlite3.connect(DB_PATH) as c:
        c.execute("DELETE FROM portfolio_positions WHERE portfolio_id=?", (pid,))
        c.execute("DELETE FROM risk_runs WHERE portfolio_id=?", (pid,))
        cur = c.execute("DELETE FROM portfolios WHERE id=?", (pid,))
    return cur.rowcount > 0


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        # Test parse a file
        with open(sys.argv[1], "rb") as f:
            data = f.read()
        result = parse_excel_or_csv(data, filename=sys.argv[1])
        print(f"matched: {result.get('matched_count')}")
        print(f"unmatched: {len(result.get('unmatched', []))}")
        print(f"headers: {result.get('headers_used')}")
        for p in result.get("positions", [])[:5]:
            print(f"  {p['symbol']:12s} qty={p['quantity']:>5} avg=₹{p['avg_price']:.0f} "
                  f"ltp={'₹' + str(p['ltp']) if p['ltp'] else '—':>10} sector={p.get('sector','')}")
