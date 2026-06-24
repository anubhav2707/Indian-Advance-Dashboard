"""
alerts_delivery.py — Telegram + email delivery for big-player deal alerts.

Pure stdlib (urllib + smtplib) so it adds no dependencies. Each sender is a
no-op-with-warning when its env/config is unset, so the pipeline never crashes
on missing secrets (matches the project's logger.warning non-fatal convention).

Config (via config.py / .env):
  Telegram : TELEGRAM_TOKEN, TELEGRAM_CHAT_ID
  Email    : EMAIL_TO, EMAIL_FROM, SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD
"""

import json
import logging
import re
import smtplib
import time
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional

import config

logger = logging.getLogger(__name__)

_TELEGRAM_LIMIT = 4096


def _chunk(text: str, limit: int = _TELEGRAM_LIMIT) -> list:
    """Split text into <=limit chunks, preferring to break on newlines."""
    if len(text) <= limit:
        return [text]
    chunks, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > limit:
            if cur:
                chunks.append(cur)
            # a single very long line: hard-split
            while len(line) > limit:
                chunks.append(line[:limit])
                line = line[limit:]
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        chunks.append(cur)
    return chunks


def send_telegram(message: str, token: Optional[str] = None,
                  chat_id: Optional[str] = None, parse_mode: str = "HTML") -> bool:
    """Send a message via the Telegram Bot API. Returns True on success."""
    token = token or config.TELEGRAM_TOKEN
    chat_id = chat_id or config.TELEGRAM_CHAT_ID
    if not token or not chat_id:
        logger.warning("[Telegram] not configured (TELEGRAM_TOKEN/CHAT_ID unset) — skipping")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    ok_all = True
    for chunk in _chunk(message):
        payload = {
            "chat_id": chat_id,
            "text": chunk,
            "parse_mode": parse_mode,
            "disable_web_page_preview": True,
        }
        try:
            req = urllib.request.Request(
                url, data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            if not body.get("ok"):
                logger.warning(f"[Telegram] API returned not-ok: {body.get('description')}")
                ok_all = False
        except urllib.error.HTTPError as e:
            # respect rate-limit once
            if e.code == 429:
                try:
                    retry = json.loads(e.read().decode()).get("parameters", {}).get("retry_after", 2)
                except Exception:
                    retry = 2
                logger.warning(f"[Telegram] 429 rate-limited; retrying after {retry}s")
                time.sleep(retry + 0.5)
                return send_telegram(message, token, chat_id, parse_mode)
            logger.warning(f"[Telegram] HTTP {e.code}: {e.read().decode()[:200]}")
            ok_all = False
        except Exception as e:
            logger.warning(f"[Telegram] send failed: {e}")
            ok_all = False
        time.sleep(0.4)  # stay under the ~30 msg/sec global limit
    return ok_all


def _html_to_text(html: str) -> str:
    """Crude tag-strip for the plaintext email fallback part."""
    return re.sub(r"<[^>]+>", "", html)


def send_email(subject: str, body_html: str, to_addr: Optional[str] = None,
               smtp_host: Optional[str] = None, smtp_port: Optional[int] = None,
               user: Optional[str] = None, password: Optional[str] = None) -> bool:
    """Send an HTML email via SMTP (STARTTLS on 587, SSL on 465). Returns True on success."""
    to_addr   = to_addr   or config.EMAIL_TO
    smtp_host = smtp_host or config.SMTP_HOST
    smtp_port = smtp_port or config.SMTP_PORT
    user      = user      or config.SMTP_USER
    password  = password  or config.SMTP_PASSWORD
    from_addr = config.EMAIL_FROM or user or to_addr

    # EMAIL_TO may be a comma/semicolon-separated list of recipients
    recipients = [a.strip() for a in str(to_addr).replace(";", ",").split(",") if a.strip()]

    if not smtp_host or not recipients:
        logger.warning("[Email] not configured (SMTP_HOST/EMAIL_TO unset) — skipping")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = ", ".join(recipients)
    # monospace + pre-wrap so the accumulation list stays aligned
    wrapped = (
        "<html><body style='font-family:monospace;white-space:pre-wrap;"
        "font-size:13px'>" + body_html + "</body></html>"
    )
    msg.attach(MIMEText(_html_to_text(body_html), "plain", "utf-8"))
    msg.attach(MIMEText(wrapped, "html", "utf-8"))

    try:
        if int(smtp_port) == 465:
            server = smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=20)
        else:
            server = smtplib.SMTP(smtp_host, smtp_port, timeout=20)
            server.ehlo()
            server.starttls()
            server.ehlo()
        with server:
            if user and password:
                server.login(user, password)
            server.sendmail(from_addr, recipients, msg.as_string())
        return True
    except Exception as e:
        logger.warning(f"[Email] send failed: {e}")
        return False


def send_alert(excerpt_html: str, subject: str) -> dict:
    """Fan out one alert to both channels. Returns {'telegram': bool, 'email': bool}."""
    return {
        "telegram": send_telegram(excerpt_html),
        "email":    send_email(subject, excerpt_html),
    }
