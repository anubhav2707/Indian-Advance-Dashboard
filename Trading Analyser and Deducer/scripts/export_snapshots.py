#!/usr/bin/env python3
"""
Edge-snapshot exporter — Phase 2 resilience for the themarketsage.com deploy.

The backend runs on the Mac (published via Cloudflare Tunnel). When the Mac is
off, the public site would have no live API. This script dumps the most-viewed
READ-ONLY datasets to static JSON and pushes them to a Cloudflare R2 bucket. The
frontend reads live-API-first and falls back to these snapshots, so the site is
never fully dark — it just shows "cached as of <time>" until the Mac is back.

Run locally (Mac must be on, backend up on :8001):
    python3 scripts/export_snapshots.py                 # export to ./snapshots
    python3 scripts/export_snapshots.py --push          # export + push to R2

Wire it into the daily launchd job (scripts/daily_scrape.sh) AFTER the scrapes,
so each snapshot reflects the freshest data.

Push backends (auto-detected, first available wins):
    - wrangler:  npx wrangler r2 object put <bucket>/<key> --file <f> --remote
    - rclone:    rclone copy <dir> <remote>:<bucket>   (if you've configured an R2 remote)
Set the bucket via env R2_BUCKET (default: themarketsage-snapshots).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import urllib.request
import urllib.error

# (name, path) — fully-qualified GET endpoints that are parameterless + cheap.
# All verified to exist in api/main.py / routers. Extend freely: anything
# read-only and viewable belongs here.
SNAPSHOTS: list[tuple[str, str]] = [
    ("health",            "/api/health"),
    ("macro_brief",       "/api/macro/morning-brief"),
    ("macro_companies",   "/api/macro/companies"),
    ("macro_factors",     "/api/macro/factors"),
    ("macro_live",        "/api/macro/live"),
    ("strategies",        "/api/strategies"),
    ("fundamental_symbols", "/api/fundamental/symbols"),
    ("risk_default_portfolio", "/api/risk/default-portfolio"),
]

# POST endpoints whose DEFAULT request body is worth caching. The frontend fallback
# only serves these when the live request body matches `body` exactly (a custom shock
# can't be answered from a default-shock snapshot). Keep `body` byte-identical to what
# the page sends on mount — MacroIntelligence's DEFAULT_COMMODITY_SHOCKS.
POST_SNAPSHOTS: list[tuple[str, str, dict]] = [
    ("macro_simulate_default", "/api/macro/simulate",
     {"factor_changes": {"crude_oil": 10, "gold": 10, "silver": 10}}),
]

DEFAULT_BASE = os.environ.get("SNAPSHOT_API_BASE", "http://localhost:8001")
DEFAULT_OUT = Path(__file__).resolve().parent.parent / "snapshots"
R2_BUCKET = os.environ.get("R2_BUCKET", "themarketsage-snapshots")


def _fetch(base: str, path: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(base.rstrip("/") + path, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _post(base: str, path: str, body: dict, timeout: int = 300) -> bytes:
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        base.rstrip("/") + path, data=data, method="POST",
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def export(base: str, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    entries = []
    for name, path in SNAPSHOTS:
        target = out / f"{name}.json"
        try:
            body = _fetch(base, path)
            json.loads(body)  # validate it's JSON before persisting
            target.write_bytes(body)
            entries.append({"name": name, "path": path, "bytes": len(body), "ok": True})
            print(f"  ✓ {name:24s} {len(body):>9,d} B  {path}")
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError, TimeoutError) as e:
            entries.append({"name": name, "path": path, "ok": False, "error": str(e)})
            print(f"  ✗ {name:24s} SKIPPED  {path}  ({e})", file=sys.stderr)

    for name, path, reqbody in POST_SNAPSHOTS:
        target = out / f"{name}.json"
        try:
            body = _post(base, path, reqbody)
            json.loads(body)
            target.write_bytes(body)
            entries.append({"name": name, "path": path, "method": "POST", "bytes": len(body), "ok": True})
            print(f"  ✓ {name:24s} {len(body):>9,d} B  POST {path}")
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError, TimeoutError) as e:
            entries.append({"name": name, "path": path, "method": "POST", "ok": False, "error": str(e)})
            print(f"  ✗ {name:24s} SKIPPED  POST {path}  ({e})", file=sys.stderr)

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": base,
        "count_ok": sum(1 for e in entries if e["ok"]),
        "count_total": len(entries),
        "entries": entries,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"\nmanifest: {manifest['count_ok']}/{manifest['count_total']} ok  →  {out}/manifest.json")
    return manifest


def push(out: Path, bucket: str) -> int:
    files = sorted(out.glob("*.json"))
    if not files:
        print("nothing to push", file=sys.stderr)
        return 1

    if shutil.which("wrangler") or shutil.which("npx"):
        runner = ["wrangler"] if shutil.which("wrangler") else ["npx", "wrangler"]
        rc = 0
        for f in files:
            cmd = [*runner, "r2", "object", "put", f"{bucket}/{f.name}",
                   "--file", str(f), "--remote", "--content-type", "application/json"]
            print("  $", " ".join(cmd))
            rc |= subprocess.call(cmd)
        return rc

    if shutil.which("rclone"):
        cmd = ["rclone", "copy", str(out), f"r2:{bucket}", "--include", "*.json"]
        print("  $", " ".join(cmd))
        return subprocess.call(cmd)

    print(
        "No push tool found. Install wrangler (`npm i -g wrangler`) and run:\n"
        f"  for f in {out}/*.json; do wrangler r2 object put {bucket}/$(basename $f) "
        "--file $f --remote --content-type application/json; done",
        file=sys.stderr,
    )
    return 2


def main() -> int:
    ap = argparse.ArgumentParser(description="Export read-only datasets to JSON snapshots for edge fallback.")
    ap.add_argument("--base", default=DEFAULT_BASE, help=f"backend base URL (default {DEFAULT_BASE})")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"output dir (default {DEFAULT_OUT})")
    ap.add_argument("--push", action="store_true", help="push snapshots to R2 after export")
    ap.add_argument("--bucket", default=R2_BUCKET, help=f"R2 bucket name (default {R2_BUCKET})")
    args = ap.parse_args()

    print(f"Exporting snapshots from {args.base} → {args.out}")
    manifest = export(args.base, args.out)
    if manifest["count_ok"] == 0:
        print("ERROR: 0 snapshots succeeded — is the backend up on :8001?", file=sys.stderr)
        return 1
    if args.push:
        print(f"\nPushing to R2 bucket: {args.bucket}")
        return push(args.out, args.bucket)
    return 0


if __name__ == "__main__":
    sys.exit(main())
