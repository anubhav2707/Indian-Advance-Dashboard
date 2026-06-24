"""Load the YAML knowledge base and build the propagation graph.

Phase 1 runs entirely in memory from knowledge/. Move to Postgres in Phase 4.
Edges are oriented for PROPAGATION: from a news source toward affected company.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import networkx as nx
import yaml

from .models import EntityNode, ThemeNode

# Resolve relative to this file so it works regardless of CWD.
# Layout: service/app/knowledge.py -> service/app/ -> service/ -> repo root -> knowledge/
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
KNOWLEDGE_DIR = Path(os.getenv("KNOWLEDGE_DIR", str(_REPO_ROOT / "knowledge")))


class Knowledge:
    def __init__(self, dossiers, entities, themes, sectors, rules, config, graph):
        self.dossiers: dict[str, dict] = dossiers          # ticker -> dossier dict
        self.entities: dict[str, EntityNode] = entities     # entity_id -> node
        self.themes: dict[str, ThemeNode] = themes          # theme_id -> node
        self.sectors: dict[str, dict] = sectors             # sector_id -> raw sector dict
        self.rules: list[dict] = rules                      # propagation rules
        self.config: dict = config                          # thresholds/decay/reliability
        self.graph: nx.MultiDiGraph = graph

    @property
    def universe(self) -> list[str]:
        return sorted(self.dossiers.keys())

    def candidate_paths(self, start: str, max_hops: int | None = None) -> list[list[dict]]:
        """All propagation paths from `start` ending on a company ticker.

        Returns a list of paths; each path is a list of hop dicts:
        {"from": node, "edge": edge_type, "to": node, **edge_meta}.

        Competitive hop cap: at most 1 competes_with edge per path.
        Prevents infinite cycles: A→B(competes)→C(competes)→D(competes)→...
        """
        max_hops = max_hops or int(self.config.get("max_hops", 3))
        if start not in self.graph:
            return []
        results: list[list[dict]] = []

        def walk(node: str, path: list[dict], depth: int, n_competes: int):
            if depth > max_hops:
                return
            for _, nbr, data in self.graph.out_edges(node, data=True):
                edge_type = data.get("type", "")
                # Cap competitive chain at 1 hop — prevents cycles and noise
                new_n_competes = n_competes + (1 if edge_type == "competes_with" else 0)
                if new_n_competes > 1:
                    continue
                hop = {"from": node, "to": nbr, "edge": edge_type,
                       **{k: v for k, v in data.items() if k != "type"}}
                new_path = path + [hop]
                if nbr in self.dossiers:           # reached a covered company
                    results.append(new_path)
                if depth + 1 <= max_hops:
                    walk(nbr, new_path, depth + 1, new_n_competes)

        walk(start, [], 1, 0)

        # Direct self-path: when the news subject IS a covered company
        if start in self.dossiers:
            results.append([{"from": start, "to": start, "edge": "self"}])

        # dedupe by (ticker, edge-signature)
        seen, deduped = set(), []
        for p in results:
            sig = (p[-1]["to"], tuple((h["from"], h["edge"], h["to"]) for h in p))
            if sig not in seen:
                seen.add(sig)
                deduped.append(p)
        return deduped


def _load_dir(path: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not path.exists():
        return out
    for f in path.glob("*.yaml"):
        if f.name.startswith("_"):
            continue
        out[f.stem] = yaml.safe_load(f.read_text()) or {}
    return out


def load_knowledge(base: Path | None = None) -> Knowledge:
    base = base or KNOWLEDGE_DIR
    dossiers = {k.upper(): v for k, v in _load_dir(base / "dossiers").items()}
    entities = {k: EntityNode(entity_id=k, **{kk: vv for kk, vv in (_squash(v)).items() if kk != "entity_id"})
                for k, v in _load_dir(base / "entities").items()}
    themes = {k: ThemeNode(theme_id=k, **{kk: vv for kk, vv in (_squash(v)).items() if kk != "theme_id"})
              for k, v in _load_dir(base / "themes").items()}
    sectors = _load_dir(base / "sectors")
    rules_doc = yaml.safe_load((base / "rules" / "propagation_rules.yaml").read_text())
    rules = rules_doc.get("rules", [])
    config = rules_doc.get("config", {})
    graph = build_graph(dossiers, entities, themes, sectors)
    return Knowledge(dossiers, entities, themes, sectors, rules, config, graph)


def _squash(node_yaml: dict) -> dict:
    """Flatten the section-y entity/theme YAML into kwargs for the model."""
    flat: dict[str, Any] = {}
    for v in node_yaml.values():
        if isinstance(v, dict):
            flat.update(v)
    flat.update({k: v for k, v in node_yaml.items() if not isinstance(v, dict)})
    return flat


def build_graph(dossiers, entities, themes, sectors=None) -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    for t in dossiers:
        g.add_node(t, kind="company")
    for eid, e in entities.items():
        # Region YAML files use type="region" — label them correctly in the graph
        node_kind = "region" if getattr(e, "type", "") == "region" else "entity"
        g.add_node(eid, kind=node_kind)
        for link in e.links_to_universe:
            company = str(link.get("company", "")).upper()
            if company:
                g.add_edge(eid, company, type=link.get("edge", "customer_of"),
                           segment=link.get("segment"), revenue_share=link.get("revenue_share_est"))
        for theme_id in e.themes:
            g.add_node(theme_id, kind="theme")
            g.add_edge(eid, theme_id, type="theme_member")

        # Entity → entity edges (commodity input_of, customer invested_in competitor, geopolitical affects)
        for link in getattr(e, "links_to_entities", []) or []:
            target = link.get("entity")
            if target:
                g.add_node(target, kind="entity")
                g.add_edge(eid, target,
                           type=link.get("edge", "input_of"),
                           cost_share_pct=link.get("cost_share_pct"),
                           stake_pct=link.get("stake_pct"))

        # Shorthand competes_with between OEM entities (UC5 competitive chain)
        for comp in getattr(e, "competes_with_entities", []) or []:
            target = comp if isinstance(comp, str) else comp.get("entity", "")
            if target:
                g.add_node(target, kind="entity")
                g.add_edge(eid, target, type="competes_with")
    for tid, th in themes.items():
        g.add_node(tid, kind="theme")
        for m in th.members:
            ent = m.get("entity")
            if ent:
                g.add_edge(tid, ent, type="has_member", role=m.get("role"))
                g.add_edge(ent, tid, type="theme_member")  # so an actor can reach its theme
                # member's own links into the universe (e.g. HP -> DIXON)
                for link in m.get("links_to_universe", []) or []:
                    company = str(link.get("company", "")).upper()
                    if company:
                        g.add_edge(ent, company, type=link.get("edge", "customer_of"),
                                   segment=link.get("segment"))
    # competitor edges (both directions) from dossiers
    for t, d in dossiers.items():
        for comp in (d.get("relationships", {}) or {}).get("competitors", []) or []:
            ticker = _to_ticker(comp, dossiers)
            if ticker and ticker != t:
                g.add_edge(ticker, t, type="competes_with")

    # sector nodes + sector_member edges (macro fan-out relay)
    for sid, sec in (sectors or {}).items():
        g.add_node(sid, kind="sector")
        for member in sec.get("members", []) or []:
            ticker = str(member.get("ticker", "")).upper()
            if ticker in dossiers:
                g.add_edge(sid, ticker,
                           type="sector_member",
                           base_weight=member.get("base_weight", 1.0),
                           direction_overrides=member.get("direction_overrides") or {})

    # macro entity → sector edges (from entity's links_to_sectors)
    for eid, e in entities.items():
        for link in getattr(e, "links_to_sectors", []) or []:
            sector_id = link.get("sector")
            if sector_id and sector_id in (sectors or {}):
                g.add_edge(eid, sector_id,
                           type="affects_sector",
                           event_type=link.get("event_type", "affects"))

    # Geographic exposure edges: region --[regional_market_for]--> entity
    # Built from entity.geographic_exposure so any customer with geo data
    # automatically becomes reachable from the corresponding region node.
    # BFS path: region → entity → EMS company (2-hop, scaled by geo_revenue_share)
    for eid, e in entities.items():
        for geo in getattr(e, "geographic_exposure", []) or []:
            raw_region = geo.get("region", "")
            if not raw_region:
                continue
            # Normalise to snake_case id: "North America" → "north_america"
            region_id = raw_region.lower().replace(" ", "_")
            geo_share = float(geo.get("revenue_share_pct", 50)) / 100.0
            # Ensure the region node exists (may already exist from a region YAML entity)
            if region_id not in g.nodes:
                g.add_node(region_id, kind="region")
            g.add_edge(region_id, eid,
                       type="regional_market_for",
                       geo_revenue_share=geo_share,
                       segments=geo.get("segments", []))

    return g


def _to_ticker(name: str, dossiers: dict) -> str | None:
    """Best-effort map a company display name to a covered ticker."""
    name_u = name.upper()
    for t in dossiers:
        if t in name_u:
            return t
    return None


# module-level singleton (load once)
KB: Knowledge | None = None


def get_kb() -> Knowledge:
    global KB
    if KB is None:
        KB = load_knowledge()
    return KB


def invalidate_kb() -> None:
    """Force the next get_kb() call to reload from disk.

    Called by report_writer.py (Stage 4) after a successful, integrity-checked
    write to knowledge/dossiers/*.yaml.
    """
    global KB
    KB = None
