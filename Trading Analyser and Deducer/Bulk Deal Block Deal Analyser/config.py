"""
Central configuration for Bulk/Block Deal Analyser
"""

import os

# ─── Paths ────────────────────────────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH  = os.path.join(BASE_DIR, "deals.db")
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)

# Load a project-root .env (secrets: Telegram token, SMTP, endpoint overrides) if present.
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(BASE_DIR, ".env"))
except Exception:
    pass


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default)

# ─── NSE Scraper ──────────────────────────────────────────────────────────────
NSE_BASE_URL   = "https://www.nseindia.com"
# Range API: ?optionType=bulk_deals&from=DD-MM-YYYY&to=DD-MM-YYYY
# NOTE: this JSON endpoint CAPS each response at ~70 rows (paginated) → truncates
# busy days. The CSV archive below returns the COMPLETE current-day deal list, so
# it's the primary source for bulk/block (see DEAL_SOURCE_* chains).
NSE_DEALS_API  = "/api/historicalOR/bulk-block-short-deals"
NSE_BULK_CSV   = _env("NSE_BULK_CSV",  "https://nsearchives.nseindia.com/content/equities/bulk.csv")
NSE_BLOCK_CSV  = _env("NSE_BLOCK_CSV", "https://nsearchives.nseindia.com/content/equities/block.csv")
REQUEST_DELAY  = 2.0   # seconds between API calls (be polite)
SESSION_REFRESH_EVERY = 40  # re-init session every N requests

NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept":          "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Referer":         "https://www.nseindia.com/report-detail/display-bulk-and-block-deals",
    "Connection":      "keep-alive",
    "DNT":             "1",
}

# ─── Promoter / Insider Keywords ─────────────────────────────────────────────
# Entities whose names contain ANY of these substrings are flagged as promoter-linked.
# Extend this list as you discover company-specific promoter entities.
PROMOTER_KEYWORDS = [
    "promoter", "promoters", "founder", "founders",
    "family trust", "holdings pvt", "holdings limited",
    "ventures pvt", "ventures limited", "enterprises pvt",
    "capital pvt", "capital limited", "investment pvt",
    "finvest", "fininvest", "finance pvt",
    # known promoter-group suffixes (add more as needed)
]

# ─── Institutional Keywords ───────────────────────────────────────────────────
INSTITUTION_KEYWORDS = [
    # Mutual Funds
    "mutual fund", "mf ", " mf", "asset management", "amc",
    "sbi mf", "hdfc mf", "icici pru", "nippon", "axis mf",
    "kotak mf", "dsp", "franklin", "invesco", "mirae",
    "tata mf", "uti", "l&t mf", "aditya birla",
    # FIIs / FPIs
    "fii", "fpi", "foreign portfolio", "llc", "inc.", "ltd.",
    "capital markets", "securities", "investment fund",
    "hedge fund", "asset mgmt", "asset management",
    # Insurance
    "life insurance", "lic", "general insurance",
    "insurance company",
    # Banks / NBFCs
    "bank", "nbfc",
]

# ─── Signal Thresholds ────────────────────────────────────────────────────────
# Unusual activity: flag if today's deal count > N * historical_avg
UNUSUAL_ACTIVITY_MULTIPLIER = 3.0
# Minimum historical trading days needed before firing unusual-activity alert
MIN_HISTORY_DAYS = 10

# Institutional conviction: flag if same institution buys in >= N sessions
CONVICTION_MIN_SESSIONS = 3
# Look-back window (calendar days) for conviction detection
CONVICTION_LOOKBACK_DAYS = 30

# Price impact study windows (trading days after deal date)
PRICE_IMPACT_WINDOWS = [5, 10, 30]

# ─── Scheduler ────────────────────────────────────────────────────────────────
# Time to run daily fetch (24h format, IST)
DAILY_RUN_TIME = "18:30"   # after market close

# ─── Alerts ───────────────────────────────────────────────────────────────────
ALERT_OUTPUT_FILE = os.path.join(DATA_DIR, "alerts.csv")
REPORT_OUTPUT_FILE = os.path.join(DATA_DIR, "daily_report.csv")


# ══════════════════════════════════════════════════════════════════════════════
# Insider / SAST scraping (SEBI PIT Reg 7 + SAST Reg 29/31)
# ══════════════════════════════════════════════════════════════════════════════
# These NSE endpoints were only PARTIALLY verifiable during research (NSE rotates
# private paths). They are env-overridable so a path drift can be fixed WITHOUT a
# code change. Run `python main.py insider-test` to confirm they return data.
NSE_PIT_API     = _env("NSE_PIT_API",  "/api/corporates-pit")          # ?index=equities&from_date=&to_date=
NSE_SAST_API    = _env("NSE_SAST_API", "/api/corporate-disclosure-sast")  # corporate-sast 404s; probe via insider-test
NSE_PIT_WARMUP  = "https://www.nseindia.com/companies-listing/corporate-filings-insider-trading"
NSE_SAST_WARMUP = "https://www.nseindia.com/companies-listing/corporate-filings-regulation-29"

# Direction classification is by case-insensitive SUBSTRING because NSE's own enum
# strings carry typos ('Revokation', 'Invocation of pledge') and undocumented values.
INSIDER_BUY_KEYWORDS    = ["buy", "purchase", "acqui", "allot", "subscrib", "esop", "gift", "invoc"]
INSIDER_SELL_KEYWORDS   = ["sell", "sale", "dispos", "transfer", "off market", "off-market"]
INSIDER_PLEDGE_KEYWORDS = ["ledge", "revok", "encumb"]   # 'ledge' matches Pledge/pledge

# ── Per-deal-type source selection ────────────────────────────────────────────
# Comma-priority chain: tries each source in order, stops at the first non-empty.
# Sources: 'csv' (NSE CSV archive — COMPLETE day, no cap, no login, no browser),
#          'nse' (historicalOR JSON — capped ~70/req, Playwright/Chrome),
#          'screener' (screener.in /trades/ — paginated, login via SCREENER_* env).
# bulk/block: CSV primary (fixes the 70-cap), NSE then screener as fallbacks.
# insider/SAST: screener only (NSE PIT returns 0 rows, SAST 404s).
DEAL_SOURCE_BULK    = _env("DEAL_SOURCE_BULK",    "csv,nse,screener")
DEAL_SOURCE_BLOCK   = _env("DEAL_SOURCE_BLOCK",   "csv,nse,screener")
DEAL_SOURCE_INSIDER = _env("DEAL_SOURCE_INSIDER", "screener")
DEAL_SOURCE_SAST    = _env("DEAL_SOURCE_SAST",    "screener")
# Overlap window for screener's deal_date__gt / reporting_date__gt params on daily runs.
SCREENER_TRADES_LOOKBACK_DAYS = int(_env("SCREENER_TRADES_LOOKBACK_DAYS", "45"))
# Safety cap on paginated screener feed pages per run.
SCREENER_MAX_PAGES  = int(_env("SCREENER_MAX_PAGES", "25"))

# ══════════════════════════════════════════════════════════════════════════════
# Big-player watchlist alerts  →  Telegram + email
# ══════════════════════════════════════════════════════════════════════════════
# Trailing window (calendar days) for: (a) scanning new watchlist deals to alert on,
# and (b) the "accumulation" list. Set 45-60 for a 1-2 month view.
WATCHLIST_LOOKBACK_DAYS      = int(_env("WATCHLIST_LOOKBACK_DAYS", "45"))
# How far back to SCAN for new deals to alert on (separate from the accumulation
# window above). Small so a daily run only fires on freshly-arrived deals and the
# first run after enabling alerts doesn't blast weeks of backlog. The alert_state
# ledger still prevents any duplicate. Manual `alerts --lookback N` overrides this.
WATCHLIST_TRIGGER_DAYS       = int(_env("WATCHLIST_TRIGGER_DAYS", "7"))
# Minimum deal quantity for a watchlist match to trigger an alert (filters tiny trades).
WATCHLIST_NET_QTY_THRESHOLD  = float(_env("WATCHLIST_NET_QTY_THRESHOLD", "0"))
# Max accumulator rows shown in the excerpt.
ACCUMULATION_MAX_ROWS        = int(_env("ACCUMULATION_MAX_ROWS", "8"))
# If '1', also alert when a watchlist player SELLS/distributes (default off — accumulation focus).
BIG_PLAYERS_INCLUDE_SELLS    = _env("BIG_PLAYERS_INCLUDE_SELLS", "0") == "1"
# Which big_players categories trigger an alert. Decision: Legends + AMC/DII + FII,
# exclude prop/HFT noise (Graviton/NK Securities etc.). Override via env CSV.
WATCHLIST_ALERT_CATEGORIES   = [
    c.strip() for c in _env(
        "WATCHLIST_ALERT_CATEGORIES",
        "legend,legend_entity,amc_dii,fii",
    ).split(",") if c.strip()
]

# ─── Telegram (you have a bot — paste creds into .env) ────────────────────────
TELEGRAM_TOKEN   = _env("TELEGRAM_TOKEN")     # from @BotFather
TELEGRAM_CHAT_ID = _env("TELEGRAM_CHAT_ID")   # chat/channel id or @channelusername

# ─── Email (skipped for now — fill these to enable; delivery no-ops if unset) ─
EMAIL_TO      = _env("EMAIL_TO", "Anubhav.Khandelwal@iiflcapital.com")
EMAIL_FROM    = _env("EMAIL_FROM")            # defaults to SMTP_USER if empty
SMTP_HOST     = _env("SMTP_HOST")             # e.g. smtp.gmail.com
SMTP_PORT     = int(_env("SMTP_PORT", "587")) # 587 STARTTLS | 465 SSL
SMTP_USER     = _env("SMTP_USER")
SMTP_PASSWORD = _env("SMTP_PASSWORD")         # Gmail App Password (never commit)
