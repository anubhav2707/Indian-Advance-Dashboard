"""
Risk Analyser endpoints.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

logger = logging.getLogger(__name__)
router = APIRouter()

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, ".."))

from risk.portfolio_parser import (    # type: ignore
    parse_excel_or_csv, fetch_upstox_holdings, save_portfolio,
    load_portfolio, list_portfolios, delete_portfolio,
)
from risk.risk_engine import (         # type: ignore
    run_full_report, run_scenario, preview_trade,
)
from risk.reasoning  import build_narrative, build_executive_summary  # type: ignore
from risk.scenarios  import SCENARIOS                                 # type: ignore


# ──────────────────────────────────────────────────────────────────────────────
class PositionIn(BaseModel):
    symbol:    str
    quantity:  float
    avg_price: float
    ltp:       Optional[float] = None
    sector:    Optional[str]   = None


class SavePortfolioReq(BaseModel):
    name:      str
    source:    Optional[str] = "manual"
    positions: List[PositionIn]


class AnalyzeReq(BaseModel):
    portfolio_id: Optional[int] = None
    positions:    Optional[List[PositionIn]] = None


class TradeReq(BaseModel):
    symbol: str
    qty:    float
    side:   str       # 'buy' | 'sell'
    price:  float


class TradePreviewReq(BaseModel):
    portfolio_id: Optional[int] = None
    positions:    Optional[List[PositionIn]] = None
    trade:        TradeReq


# ──────────────────────────────────────────────────────────────────────────────
@router.get("/scenarios")
def get_scenarios():
    """Catalog of pre-built scenarios — used by UI for badges/info."""
    return [
        {
            "key":         s["key"],
            "label":       s["label"],
            "icon":        s.get("icon", ""),
            "severity":    s["severity"],
            "description": s.get("description", ""),
        }
        for s in SCENARIOS
    ]


@router.post("/upload")
async def upload_portfolio(file: UploadFile = File(...)):
    """Parse uploaded Excel/CSV → return positions (without saving)."""
    contents = await file.read()
    result = parse_excel_or_csv(contents, filename=file.filename or "")
    if "error" in result and not result.get("positions"):
        raise HTTPException(400, result["error"])
    return result


@router.get("/default-portfolio")
def default_portfolio():
    """Return the bundled default portfolio (sample CSV)."""
    csv_path = os.path.join(_HERE, "..", "risk", "default_portfolio.csv")
    if not os.path.exists(csv_path):
        raise HTTPException(404, "Default portfolio not found")
    with open(csv_path, "rb") as f:
        contents = f.read()
    result = parse_excel_or_csv(contents, filename="default_portfolio.csv")
    result["is_default"] = True
    return result


@router.get("/upstox/holdings")
def upstox_holdings():
    """Pull positions from Upstox using the access token set via /api/live-feed/token."""
    result = fetch_upstox_holdings()
    if "error" in result and not result.get("positions"):
        raise HTTPException(400, result["error"])
    return result


@router.post("/portfolios")
def create_portfolio(req: SavePortfolioReq):
    pid = save_portfolio(req.name, [p.dict() for p in req.positions], req.source or "manual")
    return {"portfolio_id": pid}


@router.get("/portfolios")
def list_portfolios_endpoint():
    return list_portfolios()


@router.get("/portfolios/{pid}")
def get_portfolio(pid: int):
    data = load_portfolio(pid)
    if "error" in data:
        raise HTTPException(404, data["error"])
    return data


@router.delete("/portfolios/{pid}")
def delete_portfolio_endpoint(pid: int):
    if delete_portfolio(pid):
        return {"deleted": pid}
    raise HTTPException(404, "Portfolio not found")


@router.post("/analyze")
def analyze(req: AnalyzeReq):
    """Run all scenarios on a portfolio and return full risk report."""
    if req.portfolio_id is not None:
        data = load_portfolio(req.portfolio_id)
        if "error" in data:
            raise HTTPException(404, data["error"])
        positions = data["positions"]
    elif req.positions:
        positions = [p.dict() for p in req.positions]
    else:
        raise HTTPException(400, "Provide either portfolio_id or positions")

    if not positions:
        raise HTTPException(400, "Portfolio has no positions")

    report = run_full_report(positions)

    # Add narratives to each scenario
    for sc in report.get("scenarios", []):
        sc["narrative"] = build_narrative(sc, report["portfolio"])

    # Executive summary across scenarios
    report["executive_summary"] = build_executive_summary(report)

    return report


@router.post("/preview-trade")
def preview_trade_endpoint(req: TradePreviewReq):
    if req.portfolio_id is not None:
        data = load_portfolio(req.portfolio_id)
        if "error" in data:
            raise HTTPException(404, data["error"])
        positions = data["positions"]
    elif req.positions:
        positions = [p.dict() for p in req.positions]
    else:
        raise HTTPException(400, "Provide either portfolio_id or positions")

    return preview_trade(positions, req.trade.dict())
