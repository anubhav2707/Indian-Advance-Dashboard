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

KNOWLEDGE_DIR = Path(os.getenv("KNOWLEDGE_DIR", "../knowledge")).resolve()


class Knowledge:
    def __init__(self, dossiers, entities, themes, rules, config, graph):
        self.dossiers: dict[str, dict] = dossiers          # ticker -> dossier dict
        self.entities: dict[str, EntityNode] = entities     # entity_id -> node
        self.themes: dict[str, ThemeNode] = themes          # theme_id -> node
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
        """
        max_hops = max_hops or int(self.config.get("max_hops", 3))
        if start not in self.graph:
            return []
        results: list[list[dict]] = []

        def walk(node: str, path: list[dict], depth: int):
            if depth > max_hops:
                return
            for _, nbr, data in self.graph.out_edges(node, data=True):
                hop = {"from": node, "to": nbr, "edge": data.get("type"), **{k: v for k, v in data.items() if k != "type"}}
                new_path = path + [hop]
                if nbr in self.dossiers:           # reached a covered company
                    results.append(new_path)
                if depth + 1 <= max_hops:
                    walk(nbr, new_path, depth + 1)

        walk(start, [], 1)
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
    rules_doc = yaml.safe_load((base / "rules" / "propagation_rules.yaml").read_text())
    rules = rules_doc.get("rules", [])
    config = rules_doc.get("config", {})
    graph = build_graph(dossiers, entities, themes)
    return Knowledge(dossiers, entities, themes, rules, config, graph)


def _squash(node_yaml: dict) -> dict:
    """Flatten the section-y entity/theme YAML into kwargs for the model.

    TODO(claude-code): map the nested YAML sections (identity/exposure/...) onto
    the EntityNode/ThemeNode fields explicitly. This naive merge assumes
    top-level-ish keys; adjust to the actual file shape.
    """
    flat: dict[str, Any] = {}
    for v in node_yaml.values():
        if isinstance(v, dict):
            flat.update(v)
    flat.update({k: v for k, v in node_yaml.items() if not isinstance(v, dict)})
    return flat


def build_graph(dossiers, entities, themes) -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    for t in dossiers:
        g.add_node(t, kind="company")
    for eid, e in entities.items():
        g.add_node(eid, kind="entity")
        for link in e.links_to_universe:
            company = str(link.get("company", "")).upper()
            if company:
                g.add_edge(eid, company, type=link.get("edge", "customer_of"),
                           segment=link.get("segment"), revenue_share=link.get("revenue_share_est"))
        for theme_id in e.themes:
            g.add_node(theme_id, kind="theme")
            g.add_edge(eid, theme_id, type="theme_member")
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
            # competitor names may be display strings; map to tickers where possible
            ticker = _to_ticker(comp, dossiers)
            if ticker and ticker != t:
                g.add_edge(ticker, t, type="competes_with")
    return g


def _to_ticker(name: str, dossiers: dict) -> str | None:
    """Best-effort map a company display name to a covered ticker.

    TODO(claude-code): replace with an explicit name->ticker alias table in
    knowledge/ (or a 'ticker' field on each competitor entry).
    """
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
