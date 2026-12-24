# -*- coding: utf-8 -*-
"""In-memory lookup layer over data/reaction_kb.json (enzyme -> known reaction pairs)."""
from __future__ import annotations

import io
import json
from collections import defaultdict
from pathlib import Path
from typing import Optional


def _dedupe_mols(mols):
    seen = set()
    out = []
    for m in mols:
        c = m.get("conn")
        if c in seen:
            continue
        seen.add(c)
        out.append(m)
    return out


def _is_primary_pair(item: dict) -> bool:
    subs = item.get("substrates") or []
    prods = item.get("products") or []
    return any(not m.get("cofactor") for m in subs) and any(not m.get("cofactor") for m in prods)


class ReactionKB:
    """Indexes known enzyme-reaction pairs by gene and by (query connectivity, role)."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        with io.open(self.path, encoding="utf-8") as f:
            data = json.load(f)
        self.version = data.get("version", "")
        self.sources = data.get("sources", [])
        self.reactions = data.get("reactions", [])
        self.by_gene: dict[str, list[dict]] = defaultdict(list)
        self.by_conn_role: dict[tuple[str, str], list[dict]] = defaultdict(list)

        for rec in self.reactions:
            for m in rec.get("substrates", []) + rec.get("products", []):
                m["cofactor"] = bool(m.get("cofactor"))
            self.by_gene[rec["gene"]].append(rec)
            for conn in {m["conn"] for m in rec["substrates"]}:
                self.by_conn_role[(conn, "downstream")].append(rec)
            for conn in {m["conn"] for m in rec["products"]}:
                self.by_conn_role[(conn, "upstream")].append(rec)

        for gene in list(self.by_gene):
            self.by_gene[gene].sort(
                key=lambda r: (0 if _is_primary_pair(r) else 1, 0 if r["id"].startswith("RHEA:") else 1, r["id"])
            )

    @property
    def n_genes(self) -> int:
        return len(self.by_gene)

    # ------------------------------------------------------------------ #
    # Gene-level helpers
    # ------------------------------------------------------------------ #
    def _gene_records(self, gene: str) -> list[dict]:
        if not gene:
            return []
        g = gene.strip()
        return self.by_gene.get(g) or self.by_gene.get(g.upper()) or []

    def gene_count(self, gene: str) -> int:
        return len(self._gene_records(gene))

    def query_gene_match_count(self, gene: str, qconn: Optional[str], role: str) -> int:
        """Number of this gene's reactions that contain the query on the role-appropriate side."""
        if not qconn:
            return 0
        side = "products" if role == "upstream" else "substrates"
        n = 0
        for rec in self._gene_records(gene):
            if qconn in {m["conn"] for m in rec.get(side, [])}:
                n += 1
        return n

    # ------------------------------------------------------------------ #
    # Query -> known partner molecules + associated genes
    # ------------------------------------------------------------------ #
    def query_matches(
        self,
        qconn: Optional[str],
        role: str,
        rank_by_gene: Optional[dict] = None,
        max_groups: int = 10,
    ) -> dict:
        rank_by_gene = rank_by_gene or {}
        base = {
            "available": True,
            "query_role": role,
            "partner_role": "product" if role == "downstream" else "substrate",
            "total_groups": 0,
            "shown": 0,
            "items": [],
        }
        if not qconn:
            return base

        recs = self.by_conn_role.get((qconn, role), [])
        if not recs:
            return base

        # If the query is the substrate (downstream), partners are on the product side.
        # If the query is the product (upstream), partners are on the substrate side.
        partner_side = "products" if role == "downstream" else "substrates"
        groups: dict[tuple, dict] = {}

        for rec in recs:
            partners = [m for m in rec.get(partner_side, []) if m["conn"] != qconn]
            partners = _dedupe_mols(partners)
            primary = [m for m in partners if not m.get("cofactor")]
            cofactors = [m for m in partners if m.get("cofactor")]
            if not primary and not cofactors:
                continue
            display = primary[:4] if primary else cofactors[:4]
            extra = cofactors[:8] if primary else []
            key = (
                tuple(sorted(m["conn"] for m in display)),
                tuple(sorted(m["conn"] for m in extra)),
            )
            g = groups.get(key)
            if g is None:
                g = {
                    "partners": display,
                    "cofactors": extra,
                    "partners_are_cofactors": not bool(primary),
                    "genes": [],
                    "reaction_ids": [],
                    "sources": [],
                    "pmids": [],
                    "reaction_count": 0,
                }
                groups[key] = g
            if rec["gene"] not in g["genes"]:
                g["genes"].append(rec["gene"])
            if rec["id"] not in g["reaction_ids"]:
                g["reaction_ids"].append(rec["id"])
            if rec.get("source") and rec["source"] not in g["sources"]:
                g["sources"].append(rec["source"])
            for p in rec.get("pmids", []):
                if p not in g["pmids"]:
                    g["pmids"].append(p)
            g["reaction_count"] += 1

        items = []
        for g in groups.values():
            hits = [(rank_by_gene[gene], gene) for gene in g["genes"] if gene in rank_by_gene]
            hits.sort()
            g["candidate_genes"] = [{"gene": gene, "rank": int(rank)} for rank, gene in hits]
            cand = [h["gene"] for h in g["candidate_genes"]]
            g["genes"] = cand + sorted([gene for gene in g["genes"] if gene not in cand])
            g["pmids"] = g["pmids"][:4]
            g["reaction_ids"] = g["reaction_ids"][:4]
            g["_min_rank"] = hits[0][0] if hits else 10**9
            items.append(g)

        items.sort(
            key=lambda g: (
                0 if g["candidate_genes"] else 1,
                g["_min_rank"],
                -len(g["genes"]),
                g["reaction_ids"][0] if g["reaction_ids"] else "",
            )
        )
        total = len(items)
        items = items[:max_groups]
        for g in items:
            g.pop("_min_rank", None)
        base.update({"total_groups": total, "shown": len(items), "items": items})
        return base

    # ------------------------------------------------------------------ #
    # One enzyme -> all known reaction pairs (for the dialog)
    # ------------------------------------------------------------------ #
    def enzyme_reactions(
        self,
        gene: str,
        qconn: Optional[str] = None,
        query_role: Optional[str] = None,
        limit: int = 8,
        offset: int = 0,
    ) -> dict:
        recs = self._gene_records(gene)
        if not recs:
            return {
                "available": False,
                "gene": gene,
                "total": 0,
                "offset": offset,
                "limit": limit,
                "items": [],
                "has_more": False,
                "query_role": query_role,
                "matches_query_total": 0,
            }

        prepared = []
        for rec in recs:
            s_conns = {m["conn"] for m in rec["substrates"]}
            p_conns = {m["conn"] for m in rec["products"]}
            in_subs = bool(qconn) and qconn in s_conns
            in_prods = bool(qconn) and qconn in p_conns
            matches = in_subs or in_prods
            qside = "substrates" if in_subs else ("products" if in_prods else None)
            role_match = (query_role == "downstream" and in_subs) or (query_role == "upstream" and in_prods)
            subs = sorted(rec["substrates"], key=lambda m: (m.get("cofactor", False),))
            prods = sorted(rec["products"], key=lambda m: (m.get("cofactor", False),))
            item = {
                "id": rec["id"],
                "display_id": rec["id"] if rec["id"].startswith("RHEA:") else rec["source"],
                "source": rec["source"],
                "pmids": rec.get("pmids", [])[:6],
                "matches_query": matches,
                "query_side": qside,
                "role_match": bool(role_match),
                "substrates": subs,
                "products": prods,
            }
            prepared.append(item)

        prepared.sort(
            key=lambda it: (
                0 if it["matches_query"] else 1,
                0 if it["role_match"] else 1,
                0 if _is_primary_pair(it) else 1,
                it["display_id"],
            )
        )
        total = len(prepared)
        matches_total = sum(1 for it in prepared if it["matches_query"])
        chunk = prepared[offset : offset + limit]
        for it in chunk:
            it.pop("role_match", None)
        return {
            "available": True,
            "gene": recs[0]["gene"],
            "total": total,
            "offset": offset,
            "limit": limit,
            "items": chunk,
            "has_more": offset + len(chunk) < total,
            "query_role": query_role,
            "matches_query_total": matches_total,
        }
