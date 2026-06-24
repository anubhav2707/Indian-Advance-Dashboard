"""
Run this once to discover the real NSE bulk/block deal API endpoints.
It opens Chrome, loads the NSE bulk/block deals report page,
and intercepts every XHR/fetch call the page makes.
"""

from playwright.sync_api import sync_playwright
import json, time

captured = []

def handle_request(request):
    url = request.url
    if "nseindia.com/api" in url or "nseindia.com/api" in url:
        print(f"  REQ  {request.method}  {url}")
        captured.append({"url": url, "method": request.method})

def handle_response(response):
    url = response.url
    if "nseindia.com/api" in url:
        try:
            body = response.json()
            n = len(body) if isinstance(body, list) else len(body.get("data", body.get("bulkDealData", body.get("blockDealData", []))))
            print(f"  RESP {response.status}  {url}  → {n} records")
        except Exception:
            print(f"  RESP {response.status}  {url}  → (non-JSON or empty)")

with sync_playwright() as p:
    browser = p.chromium.launch(
        headless=False,           # visible — easier to pass Akamai
        channel="chrome",
    )
    context = browser.new_context(
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/146.0.7680.178 Safari/537.36"
        ),
        viewport={"width": 1280, "height": 800},
        locale="en-US",
        timezone_id="Asia/Kolkata",
    )
    page = context.new_page()
    page.on("request",  handle_request)
    page.on("response", handle_response)

    print("\n[1/3] Loading NSE homepage...")
    page.goto("https://www.nseindia.com", wait_until="commit", timeout=60000)
    page.wait_for_timeout(4000)
    print(f"      Title: {page.title()[:80]}")

    print("\n[2/3] Loading bulk/block deals report page...")
    page.goto(
        "https://www.nseindia.com/report-detail/display-bulk-and-block-deals",
        wait_until="networkidle",
        timeout=60000,
    )
    page.wait_for_timeout(5000)
    print(f"      Title: {page.title()[:80]}")

    print("\n[3/3] Waiting 10s for lazy-loaded API calls...")
    page.wait_for_timeout(10000)

    print("\n\n══════ CAPTURED API CALLS ══════")
    for c in captured:
        print(f"  {c['method']}  {c['url']}")

    if not captured:
        print("  (none captured — try scrolling or changing the date on the page)")
        print("  Leaving browser open for 30s so you can interact...")
        time.sleep(30)

    browser.close()
    print("\nDone.")
