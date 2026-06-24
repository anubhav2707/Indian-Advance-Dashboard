"""
Alert generator — prints colour-coded terminal alerts and saves to CSV.
"""

import logging
import pandas as pd
from datetime import date
from typing import Optional
from colorama import Fore, Style, init as colorama_init

from config import ALERT_OUTPUT_FILE, REPORT_OUTPUT_FILE
from analyser import (
    promoter_signals,
    institutional_conviction,
    unusual_activity,
    short_squeeze_radar,
    price_impact_summary,
    master_signals,
)

colorama_init(autoreset=True)
logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# Colour helpers
# ──────────────────────────────────────────────────────────────────────────────

def _green(s): return f"{Fore.GREEN}{s}{Style.RESET_ALL}"
def _red(s):   return f"{Fore.RED}{s}{Style.RESET_ALL}"
def _yellow(s):return f"{Fore.YELLOW}{s}{Style.RESET_ALL}"
def _cyan(s):  return f"{Fore.CYAN}{s}{Style.RESET_ALL}"
def _bold(s):  return f"{Style.BRIGHT}{s}{Style.RESET_ALL}"

SIGNAL_COLORS = {
    "PROMOTER_ACCUMULATING":  _green,
    "PROMOTER_DISTRIBUTING":  _red,
    "INST_ACCUMULATION":      _green,
    "INST_DISTRIBUTION":      _red,
    "UNUSUAL_ACTIVITY":       _yellow,
    "SHORT_SQUEEZE_WATCH":    _cyan,
    "PRE_EVENT_ACTIVITY":     _yellow,
    "ACTIVITY_CLUSTER":       _cyan,
}


def _colorise(signal: str, text: str) -> str:
    fn = SIGNAL_COLORS.get(signal, lambda x: x)
    return fn(text)


# ──────────────────────────────────────────────────────────────────────────────
# Section printers
# ──────────────────────────────────────────────────────────────────────────────

def _section(title: str):
    print(f"\n{_bold('═' * 60)}")
    print(f"  {_bold(title)}")
    print(_bold('═' * 60))


def print_promoter_alerts(since_date: Optional[str] = None):
    _section("PROMOTER INTELLIGENCE")
    df = promoter_signals(since_date)
    if df.empty:
        print("  No promoter activity found.")
        return
    for _, row in df.iterrows():
        color_fn = _green if "ACCUM" in row["signal"] else _red
        sig_label = color_fn(row['signal'][:25])
        sym_label = _bold(row['symbol'][:10])
        val_cr    = row['total_value'] / 1e7
        print(
            f"  {sig_label:<25} | Symbol: {sym_label} | "
            f"Net Qty: {row['net_qty']:>12,.0f} | "
            f"Value: \u20b9{val_cr:>8.2f} Cr | Last: {row['last_date']}"
        )
        print(f"    Entities: {row.get('entities', '')[:80]}")


def print_institution_alerts():
    _section("INSTITUTIONAL CONVICTION")
    df = institutional_conviction()
    if df.empty:
        print("  No institutional conviction signals.")
        return
    for _, row in df.iterrows():
        color_fn = _green if "ACCUM" in row["signal"] else _red
        sig_label = color_fn(row['signal'][:25])
        sym_label = _bold(row['symbol'][:10])
        print(
            f"  {sig_label:<25} | Symbol: {sym_label} | "
            f"Sessions: {int(row['sessions']):>3} | "
            f"Qty: {row['total_qty']:>12,.0f} | "
            f"Avg \u20b9{row['avg_price']:>8.2f} | Last: {row['last_date']}"
        )
        print(f"    Entity: {row['client'][:80]}")


def print_unusual_activity_alerts():
    _section("UNUSUAL ACTIVITY ALERTS")
    df = unusual_activity()
    if df.empty:
        print("  No unusual activity detected.")
        return
    for _, row in df.iterrows():
        ratio_str = _bold(f"{row['ratio']:.1f}x")
        sym_label = _bold(row['symbol'][:10])
        print(
            f"  {_yellow('UNUSUAL_ACTIVITY'):<25} | "
            f"Symbol: {sym_label} | "
            f"Today: {int(row['today_count'])} deals | "
            f"Hist avg: {row['hist_mean']:.1f} | "
            f"Ratio: {ratio_str}"
        )
        entities = row.get("entities", "")
        if entities:
            print(f"    Entities: {entities[:80]}")


def print_short_squeeze_radar(since_date: Optional[str] = None):
    _section("SHORT SQUEEZE RADAR")
    df = short_squeeze_radar(since_date)
    if df.empty:
        print("  No short squeeze candidates.")
        return
    for _, row in df.iterrows():
        squeeze_tag = _red("  [SQUEEZE?]") if row.get("squeeze_flag") else ""
        direction   = row.get("price_direction") or "?"
        sym_label   = _bold(row['symbol'][:10])
        print(
            f"  {_cyan('SHORT_WATCH'):<25} | "
            f"Symbol: {sym_label} | "
            f"Sell Qty: {row['sell_qty']:>12,.0f} | "
            f"Ratio: {row['short_ratio']:.1f}x | "
            f"Price: {direction}{squeeze_tag}"
        )


def print_price_impact():
    _section("PRICE IMPACT STUDY (Historical Backtested)")
    summary = price_impact_summary()
    if isinstance(summary, pd.DataFrame) and not summary.empty:
        print(summary.to_string(index=False))
    else:
        print("  Not enough data yet. Run compute_price_impact() after accumulating deals.")


# ──────────────────────────────────────────────────────────────────────────────
# Master daily report
# ──────────────────────────────────────────────────────────────────────────────

def daily_report(since_date: Optional[str] = None, save: bool = True):
    """Print full daily report and optionally save to CSV."""
    today = date.today().strftime("%Y-%m-%d")
    print(f"\n{'═'*60}")
    print(f"  BULK / BLOCK DEAL SIGNAL REPORT — {today}")
    print(f"{'═'*60}")

    print_promoter_alerts(since_date)
    print_institution_alerts()
    print_unusual_activity_alerts()
    print_short_squeeze_radar(since_date)
    print_price_impact()

    # Master signals CSV
    signals = master_signals(since_date)
    if save and not signals.empty:
        signals.to_csv(REPORT_OUTPUT_FILE, index=False)
        print(f"\n  Report saved → {REPORT_OUTPUT_FILE}")

    print(f"\n{'═'*60}\n")
    return signals


def save_alerts_csv(since_date: Optional[str] = None):
    """Save all current alerts to CSV."""
    all_parts = []

    p = promoter_signals(since_date)
    if not p.empty:
        p["engine"] = "promoter"
        all_parts.append(p)

    i = institutional_conviction()
    if not i.empty:
        i["engine"] = "institution"
        all_parts.append(i)

    u = unusual_activity()
    if not u.empty:
        u["engine"] = "unusual_activity"
        all_parts.append(u)

    if all_parts:
        combined = pd.concat(all_parts, ignore_index=True, sort=False)
        combined.to_csv(ALERT_OUTPUT_FILE, index=False)
        print(f"[Alerts] Saved {len(combined)} alerts → {ALERT_OUTPUT_FILE}")
        return combined
    return pd.DataFrame()
