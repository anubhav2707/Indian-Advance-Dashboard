"""
Risk Analyser endpoints.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)
router = APIRouter()

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, ".."))

from risk.portfolio_parser import (    # type: ignore
    parse_excel_or_csv, save_portfolio,
    load_portfolio, list_portfolios, delete_portfolio,
)
from risk.risk_engine import (         # type: ignore
    run_full_report, run_scenario, preview_trade,
    run_custom_scenario, portfolio_metrics,
    project_to_date,
)
from risk.reasoning  import build_narrative, build_executive_summary  # type: ignore
from risk.scenarios  import SCENARIOS                                 # type: ignore


# ──────────────────────────────────────────────────────────────────────────────
class PositionIn(BaseModel):
    symbol:      str
    quantity:    float
    avg_price:   float
    ltp:         Optional[float] = None
    sector:      Optional[str]   = None
    buy_date:    Optional[str]   = None
    invested_cr: Optional[float] = None
    current_cr:  Optional[float] = None
    pnl_cr:      Optional[float] = None


class SavePortfolioReq(BaseModel):
    name:      str
    source:    Optional[str] = "manual"
    positions: List[PositionIn]


class AnalyzeReq(BaseModel):
    portfolio_id: Optional[int] = None
    positions:    Optional[List[PositionIn]] = None
    benchmark:    str = "nifty"


class TradeReq(BaseModel):
    symbol:              str
    qty:                 float
    side:                str       # 'buy' | 'sell'
    price:               float
    stop_loss_pct:       Optional[float] = None
    drawdown_budget_pct: Optional[float] = None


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
    if len(contents) > 8 * 1024 * 1024:  # 8 MB — guards against xlsx zip-bomb expansion
        raise HTTPException(400, "File too large (max 8 MB)")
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

    report = run_full_report(positions, benchmark=req.benchmark)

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


class CustomScenarioReq(BaseModel):
    positions:    Optional[List[PositionIn]] = None
    portfolio_id: Optional[int] = None
    label:        str = "Custom Scenario"
    shocks:       Dict[str, float] = Field(default_factory=dict)


@router.post("/custom-scenario")
def custom_scenario_endpoint(req: CustomScenarioReq):
    """Run a user-defined scenario with arbitrary factor shocks."""
    if req.portfolio_id is not None:
        data = load_portfolio(req.portfolio_id)
        if "error" in data:
            raise HTTPException(404, data["error"])
        positions = data["positions"]
    elif req.positions:
        positions = [p.dict() for p in req.positions]
    else:
        raise HTTPException(400, "Provide positions or portfolio_id")

    if not positions:
        raise HTTPException(400, "Portfolio has no positions")

    result = run_custom_scenario(positions, req.shocks, req.label)
    result["narrative"] = build_narrative(result, portfolio_metrics(positions))
    return result


class ProjectDateReq(BaseModel):
    positions:    Optional[List[PositionIn]] = None
    portfolio_id: Optional[int] = None
    days:         int = 365


@router.post("/project-date")
def project_date_endpoint(req: ProjectDateReq):
    """Project portfolio value forward by N days using sector CAGR estimates."""
    if req.portfolio_id is not None:
        data = load_portfolio(req.portfolio_id)
        if "error" in data:
            raise HTTPException(404, data["error"])
        positions = data["positions"]
    elif req.positions:
        positions = [p.dict() for p in req.positions]
    else:
        raise HTTPException(400, "Provide positions or portfolio_id")
    return project_to_date(positions, req.days)


@router.post("/correlation-matrix")
def correlation_matrix_endpoint(req: AnalyzeReq):
    """Compute pairwise return correlations via yfinance. Slow ~10s — call on demand."""
    if req.portfolio_id is not None:
        data = load_portfolio(req.portfolio_id)
        if "error" in data:
            raise HTTPException(404, data["error"])
        positions = data["positions"]
    elif req.positions:
        positions = [p.dict() for p in req.positions]
    else:
        raise HTTPException(400, "Provide positions or portfolio_id")

    symbols = list({(p.get("symbol") or "").upper() for p in positions if p.get("symbol")})
    if len(symbols) < 2:
        raise HTTPException(400, "Need at least 2 symbols")

    try:
        import yfinance as yf
        import pandas as pd
        tickers = [s + ".NS" for s in symbols]
        raw = yf.download(tickers, period="6mo", interval="1d",
                          auto_adjust=True, progress=False)["Close"]
        if isinstance(raw, pd.Series):
            raw = raw.to_frame()
        raw.columns = [c.replace(".NS","") for c in raw.columns]
        returns = raw.pct_change().dropna()
        corr = returns.corr().round(3)
        cols = [c for c in symbols if c in corr.columns]
        matrix = {c: {r: corr.loc[c, r] for r in cols if r in corr.index} for c in cols}
        return {"symbols": cols, "matrix": matrix}
    except Exception as e:
        raise HTTPException(500, f"Correlation compute failed: {e}")
