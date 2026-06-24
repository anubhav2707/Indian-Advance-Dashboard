"""Quick debug — prints raw API response structure."""
from scraper import NSESession
import json

sess = NSESession(headless=True)

path = "/api/historicalOR/bulk-block-short-deals?optionType=bulk_deals&from=4-04-2026&to=9-04-2026"
print(f"\nFetching: {path}\n")
raw = sess.fetch_json(path)

if raw is None:
    print("Got None — fetch failed")
elif isinstance(raw, list):
    print(f"Top-level LIST with {len(raw)} items")
    if raw:
        print("First item keys:", list(raw[0].keys()) if isinstance(raw[0], dict) else raw[0])
elif isinstance(raw, dict):
    print(f"Top-level DICT keys: {list(raw.keys())}")
    for k, v in raw.items():
        if isinstance(v, list):
            print(f"  '{k}': list of {len(v)} items")
            if v:
                print(f"    First item keys: {list(v[0].keys()) if isinstance(v[0], dict) else v[0]}")
        else:
            print(f"  '{k}': {str(v)[:80]}")
else:
    print("Unexpected type:", type(raw))
    print(str(raw)[:300])

sess.close()
