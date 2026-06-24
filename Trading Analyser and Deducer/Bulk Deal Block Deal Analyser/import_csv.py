"""
Import historical bulk/block/short-selling data from NSE CSV exports.

Expects files in the data/ folder:
  Bulk-Deals-*.csv
  Block-Deals-*.csv
  Short-Selling-*.csv

CSV columns (bulk & block):
  Date, Symbol, Security Name, Client Name, Buy / Sell,
  Quantity Traded, Trade Price / Wght. Avg. Price, Remarks

CSV columns (short selling):
  Date, Symbol, Security Name, Quantity
"""

import os
import glob
import pandas as pd
from datetime import datetime
from database import init_db, save_bulk_deals, save_block_deals, save_short_selling

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")


def parse_date(s: str) -> str:
    """DD-MMM-YYYY  →  YYYY-MM-DD"""
    s = str(s).strip().strip('"')
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s


def parse_qty(s) -> float:
    try:
        return float(str(s).replace(",", "").strip().strip('"') or 0)
    except Exception:
        return 0.0


def parse_price(s) -> float:
    try:
        return float(str(s).replace(",", "").strip().strip('"') or 0)
    except Exception:
        return 0.0


def load_deals_csv(filepath: str) -> list:
    """Load a bulk or block deals CSV into a list of dicts."""
    df = pd.read_csv(filepath, encoding="utf-8-sig", dtype=str)
    df.columns = [c.strip().strip('"') for c in df.columns]

    print(f"  Columns: {list(df.columns)}")
    rows = []
    for _, r in df.iterrows():
        buy_sell = str(r.get("Buy / Sell", "")).strip().upper()
        deal_type = "B" if buy_sell.startswith("BUY") or buy_sell == "B" else "S"

        rows.append({
            "deal_date":   parse_date(r.get("Date", "")),
            "symbol":      str(r.get("Symbol", "")).strip().upper(),
            "company":     str(r.get("Security Name", "")).strip(),
            "client":      str(r.get("Client Name", "")).strip(),
            "deal_type":   deal_type,
            "quantity":    parse_qty(r.get("Quantity Traded", 0)),
            "trade_price": parse_price(r.get("Trade Price / Wght. Avg. Price", 0)),
            "exchange":    "NSE",
        })
    return [r for r in rows if r["symbol"] and r["client"]]


def load_short_csv(filepath: str) -> list:
    """Load a short-selling CSV into a list of dicts."""
    df = pd.read_csv(filepath, encoding="utf-8-sig", dtype=str)
    df.columns = [c.strip().strip('"') for c in df.columns]

    print(f"  Columns: {list(df.columns)}")
    rows = []
    for _, r in df.iterrows():
        rows.append({
            "deal_date": parse_date(r.get("Date", "")),
            "symbol":    str(r.get("Symbol", "")).strip().upper(),
            "company":   str(r.get("Security Name", "")).strip(),
            "quantity":  parse_qty(r.get("Quantity", 0)),
        })
    return [r for r in rows if r["symbol"]]


def import_all():
    init_db()
    total_bulk = total_block = total_short = 0

    # ── Bulk deals ────────────────────────────────────────────────────────────
    for f in sorted(glob.glob(os.path.join(DATA_DIR, "Bulk-Deals-*.csv"))):
        print(f"\n[Bulk] {os.path.basename(f)}")
        rows = load_deals_csv(f)
        n = save_bulk_deals(rows)
        print(f"  Parsed {len(rows)} rows → inserted {n} new records")
        total_bulk += n

    # ── Block deals ───────────────────────────────────────────────────────────
    for f in sorted(glob.glob(os.path.join(DATA_DIR, "Block-Deals-*.csv"))):
        print(f"\n[Block] {os.path.basename(f)}")
        rows = load_deals_csv(f)
        n = save_block_deals(rows)
        print(f"  Parsed {len(rows)} rows → inserted {n} new records")
        total_block += n

    # ── Short selling ─────────────────────────────────────────────────────────
    for f in sorted(glob.glob(os.path.join(DATA_DIR, "Short-Selling-*.csv"))):
        print(f"\n[Short] {os.path.basename(f)}")
        rows = load_short_csv(f)
        n = save_short_selling(rows)
        print(f"  Parsed {len(rows)} rows → inserted {n} new records")
        total_short += n

    print(f"\n{'═'*50}")
    print(f"  Import complete")
    print(f"  Bulk deals inserted  : {total_bulk:,}")
    print(f"  Block deals inserted : {total_block:,}")
    print(f"  Short selling inserted: {total_short:,}")
    print(f"{'═'*50}")


if __name__ == "__main__":
    import_all()
