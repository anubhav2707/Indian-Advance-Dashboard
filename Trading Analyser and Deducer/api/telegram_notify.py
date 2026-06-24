"""
Telegram notifier for Live Feed z-score / 52W alerts.

Reuses the dedicated z-score bot configured for the trading bot
(TELEGRAM_BOT_TOKEN_ZSCORE / TELEGRAM_CHAT_ID_ZSCORE), falling back to the main
bot token/chat. Credentials live only in the gitignored .env.
"""
from __future__ import annotations

import logging
import os

import httpx
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
logger = logging.getLogger(__name__)


def _creds() -> tuple[str | None, str | None]:
    token = os.getenv("TELEGRAM_BOT_TOKEN_ZSCORE") or os.getenv("TELEGRAM_BOT_TOKEN")
    chat  = os.getenv("TELEGRAM_CHAT_ID_ZSCORE")   or os.getenv("TELEGRAM_CHAT_ID")
    return (token.strip() if token else None, chat.strip() if chat else None)


def configured() -> bool:
    t, c = _creds()
    return bool(t and c)


def send(message: str) -> bool:
    token, chat = _creds()
    if not (token and chat):
        logger.warning("Telegram z-score credentials not configured")
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {"chat_id": chat, "text": message, "parse_mode": "HTML",
               "disable_web_page_preview": True}
    last = None
    for attempt in range(2):   # one retry on transient timeout/network blip
        try:
            r = httpx.post(url, data=payload, timeout=20)
            r.raise_for_status()
            return True
        except Exception as exc:
            last = exc
    logger.warning(f"Telegram send failed (api.telegram.org unreachable?): {last}")
    return False
