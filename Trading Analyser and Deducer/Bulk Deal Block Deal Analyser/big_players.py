"""
big_players.py — match a bulk/block deal `client` name against a watchlist of
marquee investors / AMCs / FIIs, tolerating ~5-10% noise in the name.

Why fuzzy: NSE/BSE `client` fields are messy —
    "RADHAKISHAN SHIVKISHAN DAMANI"  vs  "Radhakishan Damani"
    "RARE ENTERPRISES PRIVATE LIMITED" vs "Rare Enterprises"
    "ASHISH KACHOLIA HUF" / "MUKUL MAHAVIR AGRAWAL ."
Exact/substring matching misses these. People are matched with rapidfuzz
token-set ratio (order-independent, ignores PVT/LTD/HUF noise); institutions
(short keywords like UTI/LIC) are matched by substring to avoid false hits.

Usage:
    from big_players import BigPlayerMatcher
    m = BigPlayerMatcher()                       # loads data/big_players.csv
    hit = m.match("RADHAKISHAN SHIVKISHAN DAMANI")
    # -> Match(display_name='Radhakishan Damani', category='legend',
    #          score=96.0, matched_on='Radhakishan Shivkishan Damani')

CLI self-test:
    python3 big_players.py
    python3 big_players.py "RARE ENTERPRISES PVT LTD"
"""
from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass
from typing import Optional

# rapidfuzz is strongly preferred (fast C-backed token_set_ratio).
# Falls back to stdlib difflib so the module still works before `pip install rapidfuzz`.
try:
    from rapidfuzz import fuzz as _rf_fuzz
    _HAVE_RAPIDFUZZ = True
except ImportError:  # pragma: no cover
    import difflib
    _HAVE_RAPIDFUZZ = False

_HERE = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_CSV = os.path.join(_HERE, "data", "big_players.csv")

# Default fuzzy acceptance threshold (0-100). 90 ≈ tolerate ~5-10% character/word
# noise. Lower it (e.g. 85) to catch more at the cost of more false positives.
DEFAULT_THRESHOLD = 90.0

# Tokens stripped before fuzzy compare — pure corporate/family noise that should
# never drive a match. (We KEEP meaningful words like INVESTMENTS, CAPITAL, FUND.)
_NOISE_TOKENS = {
    "PVT", "PRIVATE", "LTD", "LIMITED", "LLP", "HUF", "AND", "THE",
    "CO", "COMPANY", "MR", "MRS", "M", "S",
}


def _normalize(s: str) -> str:
    """Uppercase, drop punctuation, collapse spaces, remove noise tokens."""
    s = re.sub(r"[^A-Za-z0-9 ]+", " ", s.upper())
    toks = [t for t in s.split() if t and t not in _NOISE_TOKENS]
    return " ".join(toks)


def _token_set_ratio(a: str, b: str) -> float:
    if _HAVE_RAPIDFUZZ:
        return float(_rf_fuzz.token_set_ratio(a, b))
    # difflib fallback: sort tokens so word-order differences don't penalize.
    sa = " ".join(sorted(a.split()))
    sb = " ".join(sorted(b.split()))
    return difflib.SequenceMatcher(None, sa, sb).ratio() * 100.0


def _token_ratio(a: str, b: str) -> float:
    """Single token-to-token similarity (for fuzzy word coverage / typo tolerance)."""
    if _HAVE_RAPIDFUZZ:
        return float(_rf_fuzz.ratio(a, b))
    return difflib.SequenceMatcher(None, a, b).ratio() * 100.0


# A word in the watchlist name is "covered" if some client word is this close.
# 85 lets "JHUNJHUNWALAA" cover "JHUNJHUNWALA" (typo) but not unrelated words.
_TOKEN_COVER = 85.0


@dataclass
class Match:
    display_name: str
    category: str        # legend | legend_entity | amc_dii | fii | prop_hft
    score: float         # 100 for substring hits, 0-100 for fuzzy
    matched_on: str      # the watchlist match_string that fired
    match_type: str      # fuzzy | substring


@dataclass
class _Entry:
    display_name: str
    category: str
    match_type: str
    raw: str
    norm: str
    # significant tokens (len>=4), used as a cheap guard so a fuzzy hit must share
    # at least one real word with the client. NOT the longest token only — anchoring
    # on the longest token wrongly locked onto generic words like RESEARCH /
    # OPPORTUNITIES (missed "PARAM CAPITAL", false-matched "CCV ... OPPORTUNITIES FUND").
    anchors: tuple


class BigPlayerMatcher:
    def __init__(self, csv_path: str = _DEFAULT_CSV, threshold: float = DEFAULT_THRESHOLD):
        self.threshold = threshold
        self.entries: list[_Entry] = []
        self._load(csv_path)

    def _load(self, csv_path: str) -> None:
        with open(csv_path, newline="", encoding="utf-8") as f:
            # skip blank lines and '#' comment lines before handing to csv.DictReader
            rows = [ln for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
        reader = csv.DictReader(rows)
        for r in reader:
            raw = (r.get("match_string") or "").strip()
            if not raw:
                continue
            norm = _normalize(raw)
            anchors = tuple(t for t in norm.split() if len(t) >= 4)
            self.entries.append(_Entry(
                display_name=(r.get("display_name") or "").strip(),
                category=(r.get("category") or "").strip(),
                match_type=(r.get("match_type") or "fuzzy").strip().lower(),
                raw=raw, norm=norm, anchors=anchors,
            ))

    def match(self, client: str, threshold: Optional[float] = None) -> Optional[Match]:
        """Return the best Match for a client name, or None. Best fuzzy score wins."""
        if not client or not client.strip():
            return None
        thr = self.threshold if threshold is None else threshold
        norm = _normalize(client)
        norm_lower_raw = client.lower()

        best: Optional[Match] = None
        for e in self.entries:
            if e.match_type == "substring":
                if e.raw.lower() in norm_lower_raw or e.norm and e.norm in norm:
                    # substring hits are decisive; return immediately at score 100
                    return Match(e.display_name, e.category, 100.0, e.raw, "substring")
                continue
            # fuzzy match — three gates, all must hold (precision over recall, so
            # we don't wrongly tag a deal with a famous name):
            if e.anchors:
                client_sig = [t for t in norm.split() if len(t) >= 4]

                def _covered(tok: str) -> bool:
                    return any(_token_ratio(tok, ct) >= _TOKEN_COVER for ct in client_sig)

                # (1) at least 2 significant words shared (fuzzily) — kills bare
                #     first-name hits like "ASHISH" -> Ashish Kacholia.
                coverage = sum(1 for a in e.anchors if _covered(a))
                if coverage < min(2, len(e.anchors)):
                    continue
                # (2) the distinctive last word (surname / brand tail) must be present
                #     — kills generic-name hits like "ASHOK KUMAR" -> ...Goel.
                if not _covered(e.anchors[-1]):
                    continue
            # (3) overall similarity must clear the threshold (~5-10% noise tolerance).
            score = _token_set_ratio(norm, e.norm)
            if score >= thr and (best is None or score > best.score):
                best = Match(e.display_name, e.category, score, e.raw, "fuzzy")
        return best

    def is_big_player(self, client: str) -> bool:
        return self.match(client) is not None


# Module-level singleton for cheap reuse (load CSV once).
_default_matcher: Optional[BigPlayerMatcher] = None


def match_client(client: str) -> Optional[Match]:
    global _default_matcher
    if _default_matcher is None:
        _default_matcher = BigPlayerMatcher()
    return _default_matcher.match(client)


if __name__ == "__main__":
    import sys

    m = BigPlayerMatcher()
    engine = "rapidfuzz" if _HAVE_RAPIDFUZZ else "difflib (install rapidfuzz for better results)"
    print(f"Loaded {len(m.entries)} watchlist entries | engine: {engine} | threshold: {m.threshold}\n")

    if len(sys.argv) > 1:
        q = " ".join(sys.argv[1:])
        print(f"Query: {q!r}\n -> {m.match(q)}")
    else:
        # built-in noisy-name regression set
        samples = [
            "RADHAKISHAN SHIVKISHAN DAMANI",
            "RARE ENTERPRISES PRIVATE LIMITED",
            "MUKUL MAHAVIR AGRAWAL .",
            "ASHISH KACHOLIA HUF",
            "BENGAL FINANCE & INVESTMENT PVT LTD",
            "MADHURI MADHUSUDAN KELA",
            "ABAKKUS GROWTH FUND - 2",
            "SBI MUTUAL FUND",
            "GRAVITON RESEARCH CAPITAL LLP",
            "SOME RANDOM RETAIL GUY",          # expect None
            "RAKESH JHUNJHUNWALAA",            # typo, expect Jhunjhunwala
        ]
        for s in samples:
            r = m.match(s)
            tag = f"{r.display_name} [{r.category}] {r.score:.0f} ({r.match_type})" if r else "—  no match"
            print(f"  {s:<42} -> {tag}")
