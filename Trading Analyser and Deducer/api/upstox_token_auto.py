"""
Hands-free Upstox token generation via headless Selenium + TOTP + PIN.

Drives the Upstox OAuth dialog (mobile → TOTP → PIN → authorize), captures the
auth code from the redirect URL (https://127.0.0.1 — no server needed; the code
is read straight from the address bar), and exchanges it for an access token.

Credentials come only from .env (gitignored): UPSTOX_MOBILE, UPSTOX_TOTP_SECRET,
UPSTOX_PIN, UPSTOX_API_KEY/SECRET. A REAL authenticator TOTP secret is required
for unattended runs — without it Upstox sends a phone OTP we cannot read.

Selectors mirror the proven flow in ../Bot Working July/auto_generate_upstox_token.py.
Upstox occasionally changes its login UI; if a step can't be found, a screenshot is
saved to /tmp/upstox_login_error.png to debug.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Optional
from urllib.parse import parse_qs, urlparse

import httpx

logger = logging.getLogger(__name__)

API_BASE       = "https://api.upstox.com/v2"
AUTH_DIALOG    = f"{API_BASE}/login/authorization/dialog"
TOKEN_URL      = f"{API_BASE}/login/authorization/token"
PLACEHOLDER    = {"", "your_totp_secret_here", "YOUR_SECRET", "changeme"}


def _cfg() -> dict:
    return {
        "api_key":     os.getenv("UPSTOX_API_KEY", "").strip(),
        "api_secret":  os.getenv("UPSTOX_API_SECRET", "").strip(),
        "mobile":      os.getenv("UPSTOX_MOBILE", "").strip(),
        "totp_secret": os.getenv("UPSTOX_TOTP_SECRET", "").strip(),
        "pin":         os.getenv("UPSTOX_PIN", "").strip(),
        "redirect":    os.getenv("UPSTOX_AUTO_REDIRECT_URI", "https://127.0.0.1").strip(),
    }


def readiness() -> dict:
    """Report whether unattended auto-login is configured (no secrets revealed)."""
    c = _cfg()
    totp_ok = bool(c["totp_secret"]) and c["totp_secret"] not in PLACEHOLDER
    missing = [k for k in ("api_key", "api_secret", "mobile", "pin") if not c[k]]
    return {
        "ready": totp_ok and not missing,
        "totp_secret_configured": totp_ok,
        "missing": missing + ([] if totp_ok else ["UPSTOX_TOTP_SECRET (real authenticator secret)"]),
    }


def _totp_now(secret: str) -> str:
    import pyotp
    return pyotp.TOTP(secret).now()


def _exchange_code(code: str, c: dict) -> dict:
    resp = httpx.post(
        TOKEN_URL,
        data={
            "code": code, "client_id": c["api_key"], "client_secret": c["api_secret"],
            "redirect_uri": c["redirect"], "grant_type": "authorization_code",
        },
        headers={"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
        timeout=15,
    )
    resp.raise_for_status()
    body = resp.json()
    if not body.get("access_token"):
        raise RuntimeError(f"No access_token in Upstox response: {str(body)[:200]}")
    return body


def generate_token(headless: bool = True, timeout: int = 40) -> dict:
    """
    Run the full automated login. Returns {access_token, user_name, ...}.
    Raises RuntimeError with an actionable message on any failure.
    """
    r = readiness()
    if not r["ready"]:
        raise RuntimeError(f"Auto-login not configured. Missing: {', '.join(r['missing'])}")

    c = _cfg()

    # Imported lazily so the app starts even if selenium isn't installed.
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.support.ui import WebDriverWait

    opts = Options()
    if headless:
        opts.add_argument("--headless=new")
    for a in ("--start-maximized", "--ignore-certificate-errors", "--allow-insecure-localhost",
              "--disable-popup-blocking", "--disable-blink-features=AutomationControlled",
              "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1280,900"):
        opts.add_argument(a)
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])

    driver = webdriver.Chrome(options=opts)
    try:
        wait = WebDriverWait(driver, timeout)

        auth_url = (f"{AUTH_DIALOG}?client_id={c['api_key']}"
                    f"&redirect_uri={c['redirect']}&response_type=code")
        driver.get(auth_url)

        def grab_code() -> Optional[str]:
            if "code=" in driver.current_url:
                return parse_qs(urlparse(driver.current_url).query).get("code", [None])[0]
            return None

        def visible_inputs():
            return [el for el in driver.find_elements(By.TAG_NAME, "input")
                    if el.is_displayed() and el.is_enabled()]

        def fill_single_field(value: str, label: str, wait_s: int = 15):
            """Upstox uses ONE field for OTP/TOTP and ONE for PIN — type the whole value."""
            end = time.time() + wait_s
            while time.time() < end:
                inputs = visible_inputs()
                if inputs:
                    fld = inputs[0]
                    try:
                        fld.click(); fld.clear()
                    except Exception:
                        pass
                    fld.send_keys(value)
                    return True
                time.sleep(0.5)
            raise RuntimeError(f"could not find the {label} input field")

        def click_next():
            for xp in ("//button[contains(.,'Continue')]", "//button[contains(.,'Verify')]",
                       "//button[contains(.,'Submit')]", "//button[@type='submit']"):
                try:
                    btn = driver.find_element(By.XPATH, xp)
                    if btn.is_displayed() and btn.is_enabled():
                        btn.click(); return True
                except Exception:
                    continue
            return False

        # 1) Mobile number → Continue / Get OTP
        mobile_input = wait.until(EC.presence_of_element_located((By.ID, "mobileNum")))
        mobile_input.clear()
        mobile_input.send_keys(c["mobile"])
        wait.until(EC.element_to_be_clickable(
            (By.XPATH, "//button[contains(text(),'Get OTP') or contains(text(),'Continue')]"))).click()

        # 2) OTP / TOTP — single field, type the 6-digit authenticator code
        time.sleep(1.5)
        if not grab_code():
            fill_single_field(_totp_now(c["totp_secret"]), "OTP/TOTP")
            time.sleep(0.5); click_next()

        # 3) PIN — single field, only if Upstox shows a fresh (empty) box
        time.sleep(2.5)
        if not grab_code() and c["pin"]:
            inputs = visible_inputs()
            if inputs and not inputs[0].get_attribute("value"):
                try:
                    fill_single_field(c["pin"], "PIN", wait_s=8)
                    time.sleep(0.5); click_next()
                except Exception:
                    logger.info("PIN step not required / skipped.")

        # 4) Authorize, if Upstox shows the consent screen
        try:
            WebDriverWait(driver, 6).until(EC.element_to_be_clickable(
                (By.XPATH, "//button[contains(text(),'Authorize') or contains(text(),'Allow')]"))).click()
        except Exception:
            pass

        # 5) Capture the auth code from the redirect URL
        code = None
        for _ in range(timeout):
            code = grab_code()
            if code:
                break
            time.sleep(1)
        if not code:
            raise RuntimeError("Login flow completed but no auth code appeared in the redirect URL.")

        return _exchange_code(code, c)

    except Exception as exc:
        try:
            driver.save_screenshot("/tmp/upstox_login_error.png")
            logger.warning("Auto-login failed (%s). Screenshot: /tmp/upstox_login_error.png", exc)
        except Exception:
            pass
        raise RuntimeError(f"Upstox auto-login failed: {exc}")
    finally:
        try:
            driver.quit()
        except Exception:
            pass
