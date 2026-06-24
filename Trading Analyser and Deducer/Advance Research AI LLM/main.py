"""FastAPI app — implements service/api/openapi.yaml."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException

from .engine import analyse
from .knowledge import get_kb
from .models import ImpactNote, NewsItem

app = FastAPI(title="Trading Analyser and Deducer", version="0.1.0")


@app.get("/health")
def health():
    return {"status": "ok", "universe": get_kb().universe}


@app.post("/v1/analyse", response_model=ImpactNote)
def analyse_endpoint(news: NewsItem):
    return analyse(news)


@app.post("/v1/ingest", status_code=202)
def ingest(news: NewsItem):
    # TODO(claude-code): enqueue (Redis) and deliver the note via NEWS_SCRAPER_WEBHOOK.
    # For now, process inline so the path is exercised.
    note = analyse(news)
    return {"accepted": True, "note_id": note.id}


@app.get("/v1/universe")
def universe():
    return get_kb().universe


@app.get("/v1/dossiers/{ticker}")
def dossier(ticker: str):
    kb = get_kb()
    d = kb.dossiers.get(ticker.upper())
    if not d:
        raise HTTPException(status_code=404, detail="not covered")
    return d
