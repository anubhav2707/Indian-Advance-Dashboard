#!/usr/bin/env bash
# daily_scrape.sh — incremental data refresh for all intelligence modules
# Triggered by launchd at 12 AM (midnight) + near-midnight retries. Self-gates on:
#   • already ran today  →  silent exit (done)
#   • no internet        →  log + exit (retry in 30 min)
#   • battery < 15%      →  log + exit (retry in 30 min)
#   • battery 15-30%     →  lightweight mode (skip heavy screener)
# Plist: ~/Library/LaunchAgents/com.algoedge.daily-scrape.plist

set -euo pipefail

PROJECT_DIR="/Users/anubhav/Desktop/Trading Strategy/Trading Analyser and Deducer"
DEALS_DIR="/Users/anubhav/Desktop/Trading Strategy/Trading Analyser and Deducer/Bulk Deal Block Deal Analyser"
API_URL="http://localhost:8001"
LOG_FILE="/tmp/daily_scrape.log"
LOG_PREFIX="[$(date '+%Y-%m-%d %H:%M:%S')]"
TODAY=$(date '+%Y-%m-%d')
YESTERDAY=$(date -v-1d '+%Y-%m-%d' 2>/dev/null || date -d yesterday '+%Y-%m-%d')
DONE_FLAG="/tmp/algoedge_done_${TODAY}"   # exists only if today's run completed

# ── Helpers ──────────────────────────────────────────────────────────────────
log()  { echo "$LOG_PREFIX $*" | tee -a "$LOG_FILE"; }
die()  { echo "$LOG_PREFIX ERROR: $*" | tee -a "$LOG_FILE" >&2; exit 1; }

# ── Gate 1: already ran successfully today? ───────────────────────────────────
if [ -f "$DONE_FLAG" ]; then
    exit 0   # silent — nothing to do
fi

# ── Gate 2: time-of-day ───────────────────────────────────────────────────────
#   No early-hour skip. The plist fires at 12 AM (midnight) so the just-closed
#   trading day's EOD bulk/block deals (NSE publishes ~6-7pm IST) are captured.
HOUR=$(date +%H)

log "=== Daily scrape starting (${TODAY} ${HOUR}:$(date +%M)) ==="

# ── Gate 3: internet connectivity ────────────────────────────────────────────
INTERNET_OK=false
for attempt in 1 2 3; do
    if ping -c 1 -W 2000 8.8.8.8 >/dev/null 2>&1 || \
       curl -s --max-time 5 --head https://www.nseindia.com >/dev/null 2>&1; then
        INTERNET_OK=true
        break
    fi
    log "No internet (attempt $attempt/3) — waiting 15s…"
    sleep 15
done

if [ "$INTERNET_OK" = false ]; then
    log "RETRY: No internet after 3 attempts. Will retry in ~30 min."
    exit 0   # exit 0 so launchd doesn't mark as crashed; next interval retries
fi

# ── Gate 4: battery level ─────────────────────────────────────────────────────
BATTERY_PCT=$(pmset -g batt 2>/dev/null | grep -o '[0-9]*%' | head -1 | tr -d '%')
ON_AC=$(pmset -g batt 2>/dev/null | grep -c "AC Power" || echo "0")

LOW_BATTERY=false
if [ -n "$BATTERY_PCT" ] && [ "${ON_AC:-0}" = "0" ]; then
    if [ "$BATTERY_PCT" -lt 15 ]; then
        log "RETRY: Battery at ${BATTERY_PCT}% and not charging. Will retry in ~30 min."
        exit 0
    elif [ "$BATTERY_PCT" -lt 30 ]; then
        log "Battery at ${BATTERY_PCT}% (unplugged) — lightweight mode: skipping Screener scrape."
        LOW_BATTERY=true
    else
        log "Battery at ${BATTERY_PCT}% (unplugged) — full run."
    fi
else
    [ -n "$BATTERY_PCT" ] && log "On AC power (${BATTERY_PCT}%) — full run."
fi

wait_for_job() {
    local job_id="$1" endpoint="$2" label="$3" max_wait="${4:-1800}"
    local elapsed=0
    log "Waiting for $label (job=$job_id)…"
    while true; do
        local resp
        resp=$(curl -s "$API_URL$endpoint/$job_id" 2>/dev/null)
        local status
        status=$(echo "$resp" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('status','unknown'))" 2>/dev/null || echo "unknown")
        local done_count
        done_count=$(echo "$resp" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('done',0))" 2>/dev/null || echo "0")
        local total
        total=$(echo "$resp" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('total',0))" 2>/dev/null || echo "0")

        if [[ "$status" == "done" ]]; then
            log "$label complete: $done_count/$total"
            return 0
        fi
        if [[ "$status" == "error" || "$status" == "failed" ]]; then
            log "$label FAILED (job=$job_id)"
            return 1
        fi
        if (( elapsed >= max_wait )); then
            log "$label timed out after ${max_wait}s (still $done_count/$total)"
            return 1
        fi
        sleep 30
        elapsed=$((elapsed + 30))
        log "  $label: ${done_count}/${total}..."
    done
}

# ── 1. Ensure backend is running ─────────────────────────────────────────────
log "Checking backend…"
if ! curl -s "$API_URL/" >/dev/null 2>&1; then
    log "Backend not running — starting it…"
    cd "$PROJECT_DIR"
    nohup python3 -m uvicorn api.main:app --port 8001 --host 127.0.0.1 \
        > /tmp/uvicorn_daily.log 2>&1 &
    sleep 10
    curl -s "$API_URL/" >/dev/null 2>&1 || die "Backend failed to start"
    log "Backend started."
else
    log "Backend already running."
fi

# ── 2. Bhav copy sync (Phase 1: source DB copy, Phase 2: NSE bhav fetch) ─────
log "--- Bhav Copy Sync ---"
python3 "$PROJECT_DIR/scripts/bhav_sync.py" 2>&1 | tail -10
log "Bhav sync complete."

# ── 3. News Intelligence (28 sources, fast, incremental by dedup) ────────────
log "--- News Intelligence ---"
NEWS_JOB=$(curl -s -X POST "$API_URL/api/news/scrape" \
    -H "Content-Type: application/json" -d '{}' 2>/dev/null \
    | python3 -c "import sys,json; print(json.load(sys.stdin).get('job_id',''))" 2>/dev/null)
if [[ -n "$NEWS_JOB" ]]; then
    wait_for_job "$NEWS_JOB" "/api/news/scrape" "News" 300
else
    log "News scrape start failed — skipping"
fi

# ── 3. Deals Intelligence (incremental: yesterday → today only) ──────────────
log "--- Deals Intelligence ---"
cd "$DEALS_DIR"
python3 main.py fetch --from "$YESTERDAY" --to "$TODAY" 2>&1 | tail -5
log "Deals fetch complete."
cd "$PROJECT_DIR"

# ── 4. Company NSE data (incremental: skip stocks updated in last 6 days) ────
log "--- Company NSE data ---"
NSE_JOB=$(curl -s -X POST "$API_URL/api/company/scrape/start" \
    -H "Content-Type: application/json" \
    -d '{"index":"NIFTY 500","scrape_pdfs":false,"since_days":6}' 2>/dev/null \
    | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('job_id',''))" 2>/dev/null)
if [[ -n "$NSE_JOB" ]]; then
    NSE_TOTAL=$(curl -s "$API_URL/api/company/scrape/$NSE_JOB" 2>/dev/null \
        | python3 -c "import sys,json; print(json.load(sys.stdin).get('total',0))" 2>/dev/null || echo "0")
    log "NSE scrape: $NSE_TOTAL stocks need refresh"
    if (( NSE_TOTAL > 0 )); then
        wait_for_job "$NSE_JOB" "/api/company/scrape" "NSE company data" 3600
    else
        log "All NSE data fresh — skipping."
    fi
else
    log "NSE scrape start failed — skipping"
fi

# ── 5. Screener.in financials (skip if low battery — heaviest scrape) ─────────
log "--- Screener.in financials ---"
if [ "$LOW_BATTERY" = true ]; then
    log "Low battery — skipping Screener scrape to conserve power."
else
    SCR_JOB=$(curl -s -X POST "$API_URL/api/company/scrape/screener/start" \
        -H "Content-Type: application/json" \
        -d '{"index":"NIFTY 500","since_days":6}' 2>/dev/null \
        | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('job_id',''))" 2>/dev/null)
    if [[ -n "$SCR_JOB" ]]; then
        SCR_TOTAL=$(curl -s "$API_URL/api/company/scrape/$SCR_JOB" 2>/dev/null \
            | python3 -c "import sys,json; print(json.load(sys.stdin).get('total',0))" 2>/dev/null || echo "0")
        log "Screener: $SCR_TOTAL stocks need refresh"
        if (( SCR_TOTAL > 0 )); then
            wait_for_job "$SCR_JOB" "/api/company/scrape" "Screener financials" 3600
        else
            log "All screener data fresh — skipping."
        fi
    else
        log "Screener scrape start failed — skipping"
    fi
fi

# ── 6. Global Thematic Dashboard (regenerate daily via Claude Sonnet) ────────
log "--- Global Thematic Dashboard ---"
EXPLORE_RESP=$(curl -s -X POST "$API_URL/api/explore/generate?force=true&local=true" \
    -H "Content-Type: application/json" -d '{}' 2>/dev/null)
EXPLORE_STATUS=$(echo "$EXPLORE_RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('status', d.get('run_id','started')))" 2>/dev/null || echo "triggered")
log "Thematic dashboard: $EXPLORE_STATUS (runs async — check /api/explore/latest)"

# ── 7. AI Pulse — re-score all stocks with fresh bhav data ───────────────────
log "--- AI Pulse Refresh ---"
curl -s -X POST "$API_URL/api/ai-pulse/generate?force=true" \
    -H "Content-Type: application/json" -d '{}' >/dev/null 2>&1
log "AI Pulse: scoring triggered (runs async)"

# ── 8. Stock News Feed — scrape + Claude analysis for tracked stocks ──────────
log "--- Stock News Feed ---"
for STOCK_SYM in MM KOTAKBANK; do
    log "  Refreshing news for $STOCK_SYM…"
    curl -s -X POST "$API_URL/api/stock-news/refresh" \
        -H "Content-Type: application/json" \
        -d "{\"symbol\":\"$STOCK_SYM\",\"analyse\":true}" >/dev/null 2>&1
done
log "Stock News: refresh triggered (runs async via Claude analysis)"

# ── Done — mark today as complete so subsequent 30-min checks skip ────────────
touch "$DONE_FLAG"
# Clean up flag files older than 3 days
find /tmp -name "algoedge_done_*" -mtime +3 -delete 2>/dev/null || true
log "=== Daily scrape complete — marked done for ${TODAY} ==="
