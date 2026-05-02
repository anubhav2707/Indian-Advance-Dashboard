"""
Upstox Live Feed — bridges Upstox WebSocket API into the Bloomberg backend.
Provides real-time tick data for NSE stocks via the Upstox v3 market data feed.

Setup:
  Set UPSTOX_ACCESS_TOKEN environment variable (regenerate daily from Upstox app).
  API Key    : c1237c36-3cec-4da9-ad39-6ac011be2b7b
  User ID    : 2TBARA

Token refresh:
  Tokens expire daily at market open (09:15 IST) reset.
  To get today's token:
    1. Go to https://upstox.com/developer/apps/
    2. Click Authorize → Login → copy access_token from URL
  OR use the Upstox developer console to generate a token.

Usage:
  from services.upstox_feed import UpstoxFeed
  feed = UpstoxFeed(access_token="eyJ...", symbols=["NSE_EQ|INE002A01018"])
  await feed.start(on_tick=your_callback)
"""

import asyncio
import json
import ssl
import logging
import os
import requests
import threading
from typing import Optional, Callable, List
from datetime import datetime
from cachetools import TTLCache

logger = logging.getLogger(__name__)

# ─── Config ───────────────────────────────────────────────────────────────────
UPSTOX_API_KEY    = "c1237c36-3cec-4da9-ad39-6ac011be2b7b"
UPSTOX_AUTH_URL   = "https://api.upstox.com/v3/feed/market-data-feed/authorize"
UPSTOX_QUOTE_URL  = "https://api.upstox.com/v2/market-quote/quotes"

# Live tick store: {NSE_EQ|ISIN: tick_dict}
_tick_store: dict = {}
_tick_callbacks: List[Callable] = []
_feed_running = False
_feed_task = None

# Recent tick cache for REST polling fallback
_tick_cache = TTLCache(maxsize=1000, ttl=10)


# ─── REST Quote Fallback ──────────────────────────────────────────────────────

def get_upstox_quote(instrument_keys: List[str], access_token: str) -> dict:
    """
    Poll live quotes via Upstox REST API.
    instrument_keys: list of NSE_EQ|ISIN strings.
    """
    try:
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {access_token}",
        }
        key_str = ",".join(instrument_keys[:50])  # max 50 per call
        url = f"{UPSTOX_QUOTE_URL}?instrument_key={key_str}"
        resp = requests.get(url, headers=headers, timeout=10)
        if resp.status_code == 200:
            data = resp.json().get("data", {})
            return data
        else:
            logger.warning(f"Upstox quote failed: {resp.status_code} {resp.text[:200]}")
    except Exception as e:
        logger.warning(f"Upstox quote exception: {e}")
    return {}


def get_upstox_quote_for_symbol(isin_key: str, access_token: str) -> Optional[dict]:
    """
    Get live quote for a single symbol (e.g. NSE_EQ|INE002A01018).
    Returns normalized quote dict matching the rest of the app.
    """
    raw = get_upstox_quote([isin_key], access_token)
    if not raw:
        return None
    item = raw.get(isin_key) or next(iter(raw.values()), None)
    if not item:
        return None
    return _normalize_upstox_quote(isin_key, item)


def _normalize_upstox_quote(instrument_key: str, raw: dict) -> dict:
    """Normalize Upstox quote format to the app's standard quote format."""
    ohlc = raw.get("ohlc", {})
    return {
        "symbol": instrument_key,
        "last_price": raw.get("last_price"),
        "open":  ohlc.get("open"),
        "high":  ohlc.get("high"),
        "low":   ohlc.get("low"),
        "close": ohlc.get("close"),
        "prev_close": ohlc.get("close"),
        "change": raw.get("net_change"),
        "pct_change": raw.get("change"),
        "volume": raw.get("volume"),
        "oi": raw.get("oi"),
        "bid": raw.get("depth", {}).get("buy", [{}])[0].get("price"),
        "ask": raw.get("depth", {}).get("sell", [{}])[0].get("price"),
        "timestamp": raw.get("timestamp"),
        "source": "upstox",
    }


# ─── Authorization ────────────────────────────────────────────────────────────

def authorize_feed(access_token: str) -> Optional[str]:
    """Get authorized WebSocket URL from Upstox."""
    try:
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {access_token}",
        }
        resp = requests.get(UPSTOX_AUTH_URL, headers=headers, timeout=15)
        data = resp.json()
        if data.get("status") == "success":
            return data["data"]["authorized_redirect_uri"]
        else:
            errors = data.get("errors", [])
            msg = errors[0].get("message", "Unknown") if errors else str(data)
            logger.error(f"Upstox auth failed: {msg}")
            return None
    except Exception as e:
        logger.error(f"Upstox authorize exception: {e}")
        return None


# ─── WebSocket Feed ──────────────────────────────────────────────────────────

class UpstoxFeed:
    """
    Manages Upstox WebSocket connection for real-time price ticks.

    Usage in FastAPI startup:
        feed = UpstoxFeed(access_token=TOKEN, symbols=NSE_EQ_KEYS)
        asyncio.create_task(feed.run())

    Then in your WebSocket endpoint:
        for tick in feed.get_recent_ticks():
            await ws.send_json(tick)
    """

    def __init__(self, access_token: str, symbols: List[str] = None):
        self.access_token = access_token
        self.symbols = symbols or _get_default_symbols()
        self._running = False
        self._ws = None
        self._on_tick_callbacks: List[Callable] = []
        self.last_error: Optional[str] = None
        self.connected = False
        self.tick_count = 0

    def on_tick(self, callback: Callable):
        """Register a callback: callback(instrument_key, tick_dict)"""
        self._on_tick_callbacks.append(callback)
        return self

    def get_tick(self, instrument_key: str) -> Optional[dict]:
        """Get latest tick for a symbol."""
        return _tick_store.get(instrument_key)

    def get_all_ticks(self) -> dict:
        """Get all latest ticks."""
        return dict(_tick_store)

    async def run(self):
        """Main loop — connects, subscribes, handles reconnects."""
        import websockets as ws_lib

        self._running = True
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE

        logger.info(f"UpstoxFeed starting — {len(self.symbols)} instruments")

        while self._running:
            try:
                ws_url = authorize_feed(self.access_token)
                if not ws_url:
                    self.last_error = "Authorization failed — token may be expired"
                    logger.error(f"UpstoxFeed: {self.last_error}")
                    await asyncio.sleep(60)
                    continue

                async with ws_lib.connect(ws_url, ssl=ssl_ctx) as ws:
                    self._ws = ws
                    self.connected = True
                    logger.info("UpstoxFeed ✅ connected to Upstox")

                    # Subscribe to instruments
                    sub_msg = {
                        "guid": "bloomberg-feed-v1",
                        "method": "sub",
                        "data": {
                            "mode": "full",
                            "instrumentKeys": self.symbols[:500],  # Upstox limit
                        }
                    }
                    await ws.send(json.dumps(sub_msg).encode("utf-8"))
                    logger.info(f"UpstoxFeed subscribed to {len(self.symbols[:500])} symbols")

                    async for message in ws:
                        if not self._running:
                            break
                        try:
                            tick_data = self._decode(message)
                            if tick_data:
                                self._process_tick(tick_data)
                                self.tick_count += 1
                        except Exception as e:
                            logger.debug(f"UpstoxFeed decode error: {e}")

            except Exception as e:
                self.connected = False
                self.last_error = str(e)
                logger.warning(f"UpstoxFeed connection error: {e}. Reconnecting in 10s...")
                await asyncio.sleep(10)

        self.connected = False
        logger.info("UpstoxFeed stopped.")

    def _decode(self, message: bytes) -> Optional[dict]:
        """Try protobuf decode first, fallback to JSON."""
        try:
            # Try protobuf
            from google.protobuf.json_format import MessageToDict
            import MarketDataFeed_pb2 as pb
            feed_response = pb.FeedResponse()
            feed_response.ParseFromString(message)
            return MessageToDict(feed_response)
        except Exception:
            pass
        try:
            return json.loads(message)
        except Exception:
            return None

    def _process_tick(self, data: dict):
        """Process a decoded tick and store/broadcast it."""
        feeds = data.get("feeds", {})
        for instrument_key, feed_data in feeds.items():
            try:
                ltpc = feed_data.get("ff", {}).get("marketFF", {}).get("ltpc", {})
                full_feed = feed_data.get("ff", {}).get("marketFF", {})

                tick = {
                    "instrument_key": instrument_key,
                    "last_price":  float(ltpc.get("ltp", 0)),
                    "close":       float(ltpc.get("cp", 0)),      # prev close
                    "volume":      int(full_feed.get("vtt", 0)),
                    "timestamp":   data.get("currentTs", ""),
                    "change":      float(ltpc.get("ltp", 0)) - float(ltpc.get("cp", 1)),
                    "source": "upstox_ws",
                }
                pct = (tick["change"] / float(ltpc.get("cp", 1))) * 100 if ltpc.get("cp") else 0
                tick["pct_change"] = round(pct, 2)

                _tick_store[instrument_key] = tick
                _tick_cache[instrument_key] = tick

                # Fire callbacks
                for cb in self._on_tick_callbacks:
                    try:
                        cb(instrument_key, tick)
                    except Exception:
                        pass
            except Exception as e:
                logger.debug(f"UpstoxFeed process error for {instrument_key}: {e}")

    def stop(self):
        self._running = False


def _get_default_symbols() -> List[str]:
    """Returns a subset of key NSE stocks for default subscription."""
    return [
        # Nifty 50 heavyweights
        "NSE_EQ|INE002A01018",  # RELIANCE
        "NSE_EQ|INE467B01029",  # TCS
        "NSE_EQ|INE040A01034",  # HDFCBANK
        "NSE_EQ|INE090A01021",  # ICICIBANK
        "NSE_EQ|INE397D01024",  # HDFCLIFE (HDFC)
        "NSE_EQ|INE154A01025",  # ITC
        "NSE_EQ|INE009A01021",  # INFOSYS
        "NSE_EQ|INE062A01020",  # SBIN
        "NSE_EQ|INE018A01030",  # BHARTIARTL
        "NSE_EQ|INE585B01010",  # BAJFINANCE
        "NSE_EQ|INE721A01047",  # WIPRO
        "NSE_EQ|INE044A01036",  # SUNPHARMA
        "NSE_EQ|INE066A01021",  # KOTAKBANK
        "NSE_EQ|INE196A01026",  # HCLTECH
        "NSE_EQ|INE066F01020",  # AXISBANK
        "NSE_EQ|INE101A01026",  # HINDUNILVR
        "NSE_EQ|INE238A01034",  # TATAMOTORS
        "NSE_EQ|INE081A01020",  # TATASTEEL
        "NSE_EQ|INE848E01016",  # ONGC
        "NSE_EQ|INE020B01018",  # MARUTI
        # Indices
        "NSE_INDEX|Nifty 50",
        "NSE_INDEX|Nifty Bank",
        "NSE_INDEX|Nifty IT",
        "NSE_INDEX|Nifty Pharma",
        "NSE_INDEX|India VIX",
    ]


# ─── Global Feed Instance ─────────────────────────────────────────────────────
# Initialized lazily when first requested

_global_feed: Optional[UpstoxFeed] = None


def get_or_create_feed() -> Optional[UpstoxFeed]:
    """Get the global feed instance. Returns None if no token configured."""
    global _global_feed
    if _global_feed is not None:
        return _global_feed

    token = os.environ.get("UPSTOX_ACCESS_TOKEN", "")
    if not token:
        logger.info("UPSTOX_ACCESS_TOKEN not set — live Upstox feed disabled")
        return None

    _global_feed = UpstoxFeed(access_token=token)
    return _global_feed


def get_live_tick(instrument_key: str) -> Optional[dict]:
    """Get latest tick from in-memory store (from WebSocket feed)."""
    return _tick_store.get(instrument_key)


def get_all_live_ticks() -> dict:
    """Get all live ticks in memory."""
    return dict(_tick_store)


def set_upstox_token(token: str):
    """Update the access token at runtime (for daily refresh)."""
    global _global_feed
    os.environ["UPSTOX_ACCESS_TOKEN"] = token
    if _global_feed:
        _global_feed.access_token = token
        logger.info("Upstox token updated at runtime")
