# Deploying themarketsage.com — Cloudflare end-to-end (backend on Mac)

This publishes the platform at **themarketsage.com** with **$0/mo hosting**:

```
                 themarketsage.com   (Cloudflare DNS — moved off GoDaddy)
                          │
      ┌───────────────────┴────────────────────┐
      │                                         │
 Cloudflare Pages                     api.themarketsage.com
 (frontend SPA, always up)            (Cloudflare Tunnel → your Mac :8001)
      │                                         │
      │ live when Mac on ─────────────────────► FastAPI + 22GB data + claude CLI
      │ cached when Mac off ◄── Cloudflare R2 ◄─ daily snapshot push
```

- **Backend stays on your Mac.** No data migration, no API key, `claude -p` CLI keeps working.
- **Frontend on Cloudflare Pages**, served at the apex + www.
- **Edge snapshots on R2** keep the *viewable* site up even when the Mac is off
  (compute features — Backtester, Live Feed, Risk sim — wait for the Mac).

Cost: **$0/mo** (Cloudflare free tier covers Pages, Tunnel, DNS; R2 free tier is 10 GB
storage + free egress — snapshots are a few MB).

---

## What's already been done in the repo (code side)

| Change | File |
|---|---|
| CORS now allows `themarketsage.com`, `*.themarketsage.com`, `*.pages.dev` | `api/main.py` |
| Production build points at `https://api.themarketsage.com` | `frontend/.env.production` |
| Tunnel ingress config (api → localhost:8001) | `deploy/cloudflare/config.yml` |
| launchd: keep the tunnel running 24/7 | `deploy/cloudflare/com.algoedge.cloudflared.plist` |
| launchd: keep uvicorn running 24/7 (single worker, no reload) | `deploy/cloudflare/com.algoedge.api.plist` |
| Edge-snapshot exporter (read-only datasets → JSON → R2) | `scripts/export_snapshots.py` |

You do the account/DNS steps below.

---

## Phase 0 — Prerequisites (5 min)

- A free **Cloudflare account** (cloudflare.com).
- `cloudflared` — already installed (`/opt/homebrew/bin/cloudflared`). ✅
- GoDaddy login (to change nameservers).

---

## Phase 1 — Get themarketsage.com live

### 1.1 Move DNS to Cloudflare

1. Cloudflare dashboard → **Add a site** → `themarketsage.com` → **Free** plan.
2. Cloudflare shows **2 nameservers** (e.g. `xxx.ns.cloudflare.com`).
3. GoDaddy → your domain → **DNS → Nameservers → Change → Enter my own** → paste
   Cloudflare's two nameservers → Save.
4. Wait for Cloudflare to show the domain **Active** (minutes–few hours). You can
   continue with 1.2 meanwhile.

### 1.2 Create the Tunnel (on the Mac, project root)

```bash
cd "/Users/anubhav/Desktop/Trading Strategy/Trading Analyser and Deducer"

# Browser auth — pick themarketsage.com when prompted
cloudflared tunnel login

# Create the tunnel — note the printed UUID + creds path (~/.cloudflared/<UUID>.json)
cloudflared tunnel create themarketsage-api
```

Edit `deploy/cloudflare/config.yml` and replace **both** `REPLACE_WITH_TUNNEL_UUID`
placeholders with the UUID just printed.

```bash
# Wire the public hostname → tunnel (creates the DNS record in Cloudflare automatically)
cloudflared tunnel route dns themarketsage-api api.themarketsage.com
```

### 1.3 Run the backend + tunnel as 24/7 services

```bash
# Stop the dev --reload server first if it's running (frees :8001)
# (find it: lsof -nP -iTCP:8001 -sTCP:LISTEN ; then kill that PID)

# Backend service (uvicorn, single worker, no reload)
cp deploy/cloudflare/com.algoedge.api.plist ~/Library/LaunchAgents/
launchctl load -w ~/Library/LaunchAgents/com.algoedge.api.plist

# Tunnel service
cp deploy/cloudflare/com.algoedge.cloudflared.plist ~/Library/LaunchAgents/
launchctl load -w ~/Library/LaunchAgents/com.algoedge.cloudflared.plist
```

**Verify:**
```bash
curl -s localhost:8001/api/health            # backend up locally
curl -s https://api.themarketsage.com/api/health   # backend reachable through the tunnel
```
Both should return the health JSON.

### 1.4 Deploy the frontend to Cloudflare Pages

Easiest is the Git integration:

1. Cloudflare → **Workers & Pages → Create → Pages → Connect to Git** → pick this repo.
2. Build settings:
   - **Framework preset:** Vite
   - **Build command:** `cd frontend && npm ci && npm run build`
   - **Build output directory:** `frontend/dist`
   - **Production branch:** `main`
3. (Env vars are already baked via `frontend/.env.production`, but you can also set
   `VITE_API_URL=https://api.themarketsage.com` in **Settings → Environment variables**
   to override per-deploy.)
4. Deploy. You get a `*.pages.dev` URL — test it.
5. **Custom domain:** Pages → your project → **Custom domains** → add `themarketsage.com`
   **and** `www.themarketsage.com`. Cloudflare adds the DNS + SSL automatically.

> SPA deep links: Cloudflare Pages serves `index.html` for unknown routes by default,
> so `/risk`, `/company` etc. work on hard refresh — no `_redirects` needed (but the
> existing `public/_redirects` is harmless if present).

### 1.5 Reconfigure Upstox (only if you use Live Feed)

In the Upstox developer console, set the redirect URI to
`https://api.themarketsage.com/api/live-feed/callback`, and on the Mac set
`UPSTOX_REDIRECT_URI` to the same value in `.env`.

**Phase 1 done — the site is live.** ✅

---

## Phase 2 — Edge resilience (site stays up when the Mac is off)

### 2.1 Create an R2 bucket + public access

1. Cloudflare → **R2 → Create bucket** → `themarketsage-snapshots`.
2. Give it a public hostname: bucket → **Settings → Public access / Custom domain** →
   add `snapshots.themarketsage.com` (matches `VITE_SNAPSHOT_URL` in `.env.production`).
3. **CORS (required):** the browser fetches snapshots from `snapshots.themarketsage.com`
   while the page is on `themarketsage.com` — that's cross-origin. On the bucket →
   **Settings → CORS policy** add:
   ```json
   [{ "AllowedOrigins": ["https://themarketsage.com", "https://www.themarketsage.com"],
      "AllowedMethods": ["GET"], "AllowedHeaders": ["*"], "MaxAgeSeconds": 3600 }]
   ```
   Without this the fallback fetch is blocked by the browser and the site shows errors
   (instead of cached data) when the Mac is off.
4. Install the push tool: `npm install -g wrangler && wrangler login`.

### 2.2 Test the exporter + push

```bash
cd "/Users/anubhav/Desktop/Trading Strategy/Trading Analyser and Deducer"
python3 scripts/export_snapshots.py            # writes ./snapshots/*.json (already verified: 8/8 ok)
python3 scripts/export_snapshots.py --push     # uploads them to R2
```

Verify: `curl https://snapshots.themarketsage.com/manifest.json`

### 2.3 Automate it (append to the daily job)

Add this line to the **end** of `scripts/daily_scrape.sh` (after the scrapes), so each
snapshot reflects the freshest data:

```bash
python3 "$PROJECT_DIR/scripts/export_snapshots.py" --push >> /tmp/snapshots.log 2>&1
```

### 2.4 Frontend fallback (✅ implemented)

Done in the repo (type-checks clean, builds clean):
- `frontend/src/api/snapshotFallback.ts` — intercepts backend-down errors (network /
  timeout / Cloudflare 502/503/504/52x/530); for whitelisted read-only endpoints it
  fetches the matching R2 snapshot and serves it transparently to React Query. Installed
  on both the shared axios instance and the global axios default (covers RiskAnalyser /
  Backtester / FundamentalAnalysis). `/api/health` is deliberately NOT faked so the
  Topbar liveness light stays truthful.
- `frontend/src/components/SnapshotBanner.tsx` — full-width "Showing cached data from
  <time>" banner (mounted in `Layout.tsx`). While stale it pings the live backend every
  15s and, on recovery, clears the banner and refetches all queries with live data.
- Endpoints cached: macro morning-brief / companies / factors / live, strategies,
  fundamental symbols, risk default-portfolio. **The whitelist must stay in sync** with
  `SNAPSHOTS` in `scripts/export_snapshots.py` (Python side) and `SNAPSHOT_MAP`
  (TS side). Add a parameterless GET to both to cache more.

Behaviour: when the Mac is off, the viewable pages render last-known data with the
banner; compute pages (Backtester, Live Feed, Risk sim) show their normal "offline"
state and auto-reconnect when the Mac returns. Nothing to do here — just complete
2.1–2.3 so the snapshots exist in R2.

---

## Operations cheatsheet

```bash
# Restart backend / tunnel
launchctl kickstart -k gui/$(id -u)/com.algoedge.api
launchctl kickstart -k gui/$(id -u)/com.algoedge.cloudflared

# Logs
tail -f /tmp/algoedge-api.err /tmp/cloudflared.err

# Tunnel health
cloudflared tunnel info themarketsage-api
```

## Rollback

Nothing here is destructive or irreversible:
- Frontend: revert by pointing DNS back / re-enabling the Netlify deploy.
- Backend: `launchctl unload` both plists; the dev `start.sh` still works.
- DNS: nameservers can be pointed back to GoDaddy anytime.

---

## Known follow-ups before any *cloud* move (not needed for this Mac-based deploy)

These only matter if you later graduate the backend to AWS Lightsail/EC2 (Tier 2):
complete `requirements.txt` (bs4, PyMuPDF, scipy, pyotp, openai, selenium, openpyxl),
fix the `DATA/` vs `data/` casing bug in `data_loader.py`, ship the 22 GB of DBs to the
box, and rebuild the launchd scrapers as Linux cron/systemd timers. Tracked separately.
