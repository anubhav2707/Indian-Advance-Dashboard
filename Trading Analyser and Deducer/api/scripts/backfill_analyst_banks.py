"""Backfill Analyst Analysis (Financials / Banks) local data for the large
banks / NBFCs whose quarterly metrics the generic business-update parser cannot
read (HDFC, Axis, AU SFB, RBL, Bajaj Finance).

These names do not file standalone "provisional deposits & advances" PDFs; their
operating metrics live inside the quarterly press release / investor presentation
/ SEBI Reg. 30 intimation, in a different format for each. The per-bank extractors
in ``api/routers/analyst_analysis.py`` (``_BANK_EXTRACTORS`` / ``_build_bank_payload``)
handle that; this script just runs them and merges the result into
``api/analyst_local_data.json`` (the file the page serves from), leaving the
already-populated banks (Ujjivan, South Indian Bank, Kotak) untouched.

Run from the project root:

    python3 -m api.scripts.backfill_analyst_banks
"""

from __future__ import annotations

import json
import sys
import time
from typing import Any, Dict

from api.routers import analyst_analysis as A

# Stored entries keep only the data fields; sector/company are injected at serve time.
_KEEP_KEYS = ("periods", "metrics", "announcements", "guidance", "source_url", "fetched_at", "data_source")
_TARGET_SYMBOLS = list(A._BANK_EXTRACTORS.keys())


def _build_with_retries(company: Dict[str, Any], attempts: int = 4) -> Dict[str, Any]:
    last_exc: Exception | None = None
    for i in range(attempts):
        try:
            return A._build_company_payload("financials", company)
        except Exception as exc:  # noqa: BLE001 - BSE network is flaky; retry
            last_exc = exc
            print(f"    retry {i + 1}/{attempts} after {exc.__class__.__name__}")
            time.sleep(4)
    raise RuntimeError(f"build failed for {company['symbol']}") from last_exc


def main() -> int:
    with open(A.LOCAL_DATA_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    financials = data.setdefault("financials", {})

    companies = {c["symbol"]: c for c in A.SECTORS["financials"]["companies"]}
    for symbol in _TARGET_SYMBOLS:
        company = companies.get(symbol)
        if not company:
            print(f"!! {symbol} not in SECTORS config — skipping")
            continue
        print(f"Building {symbol} ...")
        payload = _build_with_retries(company)
        entry = {k: payload[k] for k in _KEEP_KEYS if k in payload}
        n_metrics = len(entry.get("metrics", []))
        n_periods = len(entry.get("periods", []))
        if n_metrics == 0 or n_periods == 0:
            print(f"!! {symbol} produced no data ({n_metrics} metrics / {n_periods} periods) — NOT overwriting")
            continue
        financials[symbol] = entry
        print(f"   {symbol}: {n_metrics} metrics over {n_periods} periods -> staged")

    with open(A.LOCAL_DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"\nWrote {A.LOCAL_DATA_PATH}")
    print("Financials now has:", ", ".join(sorted(financials.keys())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
