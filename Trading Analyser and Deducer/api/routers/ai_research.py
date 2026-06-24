from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from api.ai_research.llm_client import run_research_provider
from api.ai_research.memory_store import (
    create_rule,
    get_company_memory,
    list_page_profiles,
    list_playbooks,
    list_rules,
    save_feedback,
    stats,
    update_rule,
    upsert_company_memory,
    upsert_page_profile,
    upsert_playbook,
)
from api.ai_research.prompt_builder import build_context_pack


router = APIRouter()


class RuleIn(BaseModel):
    domain: str = "global"
    title: str
    rule_text: str
    examples: List[Any] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    confidence: float = 0.8
    source: str = "manual"
    active: bool = True


class RulePatch(BaseModel):
    domain: Optional[str] = None
    title: Optional[str] = None
    rule_text: Optional[str] = None
    examples: Optional[List[Any]] = None
    tags: Optional[List[str]] = None
    confidence: Optional[float] = None
    source: Optional[str] = None
    active: Optional[bool] = None


class PlaybookIn(BaseModel):
    id: str
    name: str
    role: str = "financial_research_analyst"
    description: str = ""
    steps: List[str] = Field(default_factory=list)
    output_schema: Dict[str, Any] = Field(default_factory=dict)
    tags: List[str] = Field(default_factory=list)
    active: bool = True


class PageProfileIn(BaseModel):
    page: str
    label: str
    role: str = "financial_research_analyst"
    domains: List[str] = Field(default_factory=list)
    playbooks: List[str] = Field(default_factory=list)
    required_context: List[str] = Field(default_factory=list)
    active: bool = True


class CompanyMemoryIn(BaseModel):
    sector: str = ""
    business_model: Dict[str, Any] = Field(default_factory=dict)
    key_drivers: List[Any] = Field(default_factory=list)
    suppliers: List[Any] = Field(default_factory=list)
    customers: List[Any] = Field(default_factory=list)
    risks: List[Any] = Field(default_factory=list)
    watchpoints: List[Any] = Field(default_factory=list)
    notes: str = ""


class FeedbackIn(BaseModel):
    page: str = ""
    domain: str = ""
    symbol: str = ""
    feedback_text: str
    convert_to_rule: bool = True
    title: str = ""


class ContextPackIn(BaseModel):
    provider: str = "prompt_only"
    prompt_mode: str = "compact"
    page: str = "general"
    role: Optional[str] = None
    task: str = "Research task"
    user_prompt: str = ""
    symbol: str = ""
    sector: str = ""
    domains: List[str] = Field(default_factory=list)
    playbooks: List[str] = Field(default_factory=list)
    evidence: Any = None
    output_format: Optional[str] = None


class ResearchRunIn(ContextPackIn):
    api_key: Optional[str] = None
    model: Optional[str] = None
    max_tokens: int = 1800
    temperature: float = 0.2


@router.get("/health")
def health():
    return {"status": "ok", **stats()}


@router.get("/rules")
def get_rules(
    domain: Optional[str] = Query(None),
    active: Optional[bool] = Query(True),
    limit: int = Query(200, ge=1, le=1000),
):
    return {"rules": list_rules(domain=domain, active=active, limit=limit)}


@router.post("/rules")
def post_rule(rule: RuleIn):
    try:
        return create_rule(rule.dict())
    except Exception as exc:
        raise HTTPException(400, str(exc))


@router.patch("/rules/{rule_id}")
def patch_rule(rule_id: int, patch: RulePatch):
    try:
        return update_rule(rule_id, patch.dict(exclude_unset=True))
    except KeyError:
        raise HTTPException(404, "Rule not found")
    except Exception as exc:
        raise HTTPException(400, str(exc))


@router.get("/playbooks")
def get_playbooks(active: Optional[bool] = Query(True)):
    return {"playbooks": list_playbooks(active=active)}


@router.post("/playbooks")
def post_playbook(playbook: PlaybookIn):
    try:
        return upsert_playbook(playbook.dict())
    except Exception as exc:
        raise HTTPException(400, str(exc))


@router.get("/page-profiles")
def get_page_profiles(active: Optional[bool] = Query(True)):
    return {"page_profiles": list_page_profiles(active=active)}


@router.post("/page-profiles")
def post_page_profile(profile: PageProfileIn):
    try:
        return upsert_page_profile(profile.dict())
    except Exception as exc:
        raise HTTPException(400, str(exc))


@router.get("/company/{symbol}")
def get_company(symbol: str):
    memory = get_company_memory(symbol)
    if not memory:
        raise HTTPException(404, "No company memory saved for this symbol")
    return memory


@router.put("/company/{symbol}")
def put_company(symbol: str, memory: CompanyMemoryIn):
    try:
        return upsert_company_memory(symbol, memory.dict())
    except Exception as exc:
        raise HTTPException(400, str(exc))


@router.post("/feedback")
def post_feedback(feedback: FeedbackIn):
    if not feedback.feedback_text.strip():
        raise HTTPException(400, "feedback_text is required")
    try:
        return save_feedback(
            feedback_text=feedback.feedback_text.strip(),
            page=feedback.page,
            domain=feedback.domain,
            symbol=feedback.symbol,
            convert_to_rule=feedback.convert_to_rule,
            title=feedback.title,
        )
    except Exception as exc:
        raise HTTPException(400, str(exc))


@router.post("/context-pack")
def post_context_pack(req: ContextPackIn):
    try:
        return build_context_pack(req.dict())
    except Exception as exc:
        raise HTTPException(400, str(exc))


@router.post("/run")
def post_research_run(req: ResearchRunIn):
    try:
        context_pack = build_context_pack(req.dict())
        return run_research_provider(
            context_pack=context_pack,
            provider=req.provider,
            api_key=req.api_key,
            model=req.model,
            max_tokens=req.max_tokens,
            temperature=req.temperature,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except RuntimeError as exc:
        raise HTTPException(500, str(exc))
    except Exception as exc:
        raise HTTPException(502, str(exc))
