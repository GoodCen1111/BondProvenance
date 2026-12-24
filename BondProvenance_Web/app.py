# -*- coding: utf-8 -*-
"""BondProvenance Web — FastAPI backend for the interactive website.

The heavy lifting is delegated to the verified inference bundle located at
``BondProvenance_Web_Bundle_20261222`` (sibling of this directory by default).
Set ``BP_BUNDLE_DIR`` to point somewhere else.

Endpoints
---------
GET  /                 website (static/index.html)
GET  /health           model / bundle status
POST /api/render       validate SMILES, compute descriptors, render 2D SVG
POST /api/analyze      render + predict ranked candidate enzymes + known reaction pairs
GET  /api/enzyme_reactions  known reactions (substrate -> product structures) for one enzyme
POST /predict          bundle-compatible prediction endpoint
"""
from __future__ import annotations

import copy
import logging
import os
import re
import sys
import threading
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Optional

BASE_DIR = Path(os.environ.get("BP_APP_DIR", str(Path(__file__).resolve().parent)))
DEFAULT_BUNDLE = BASE_DIR.parent / "BondProvenance_Web_Bundle_20261222"
BUNDLE_DIR = Path(os.environ.get("BP_BUNDLE_DIR", str(DEFAULT_BUNDLE))).expanduser().resolve()
STATIC_DIR = BASE_DIR / "static"
REACTION_KB_PATH = Path(os.environ.get("BP_REACTION_KB", str(BASE_DIR / "data" / "reaction_kb.json"))).expanduser()

# Offline / deterministic defaults must be set before importing the bundle modules.
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("USE_HUB_KERNELS", "NO")
os.environ.setdefault("OMP_NUM_THREADS", "4")
os.environ.setdefault("MKL_NUM_THREADS", "4")

for _p in (str(BUNDLE_DIR / "src"), str(BUNDLE_DIR), str(BASE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi import FastAPI, HTTPException, Query  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402
from rdkit import Chem, RDLogger  # noqa: E402
from rdkit.Chem import AllChem, Crippen, Descriptors, QED, rdMolDescriptors  # noqa: E402
from rdkit.Chem.Draw import rdMolDraw2D  # noqa: E402

from reaction_kb import ReactionKB  # noqa: E402

RDLogger.DisableLog("rdApp.*")
logger = logging.getLogger("bondprovenance.web")

MAX_SMILES_LEN = 2000
DEFAULT_GENE_WEIGHTS = {"chem": 0.4, "cnn": 0.2, "mlp_atompair": 0.0, "mlp_esm": 0.4}


# --------------------------------------------------------------------------- #
# Chemistry helpers
# --------------------------------------------------------------------------- #
class ChemInputError(ValueError):
    """Raised when user supplied SMILES cannot be used."""


def parse_smiles(smiles: str) -> Chem.Mol:
    if not isinstance(smiles, str) or not smiles.strip():
        raise ChemInputError("请输入或绘制一个分子结构。")
    text = smiles.strip()
    if len(text) > MAX_SMILES_LEN:
        raise ChemInputError(f"SMILES 过长（上限 {MAX_SMILES_LEN} 个字符）。")
    try:
        mol = Chem.MolFromSmiles(text)
    except Exception:
        mol = None
    if mol is None or mol.GetNumAtoms() == 0:
        raise ChemInputError("无法解析该 SMILES，请检查原子符号、括号、电荷或化合价是否正确。")
    return mol


def _round(value: float, ndigits: int = 2) -> float:
    return round(float(value), ndigits)


def mol_conn(mol: Chem.Mol) -> Optional[str]:
    """Connectivity block (first InChIKey block) used to match known reactions."""
    try:
        key = Chem.MolToInchiKey(mol)
        if key:
            return key.split("-")[0]
    except Exception:
        pass
    return None


def molecule_info(mol: Chem.Mol, canonical: str) -> dict:
    """Descriptors shown on the molecule card. Every call is failure-tolerant."""
    try:
        qed = _round(QED.qed(mol), 3)
    except Exception:
        qed = None
    try:
        inchikey = Chem.MolToInchiKey(mol) or None
    except Exception:
        inchikey = None
    try:
        rotatable = int(rdMolDescriptors.CalcNumRotatableBonds(mol))
    except Exception:
        rotatable = None
    try:
        rings = int(rdMolDescriptors.CalcNumRings(mol))
        aromatic_rings = int(rdMolDescriptors.CalcNumAromaticRings(mol))
    except Exception:
        rings = aromatic_rings = None
    return {
        "canonical_smiles": canonical,
        "formula": rdMolDescriptors.CalcMolFormula(mol),
        "molecular_weight": _round(Descriptors.MolWt(mol)),
        "exact_mass": _round(Descriptors.ExactMolWt(mol), 4),
        "logp": _round(Crippen.MolLogP(mol)),
        "tpsa": _round(rdMolDescriptors.CalcTPSA(mol)),
        "hbd": int(rdMolDescriptors.CalcNumHBD(mol)),
        "hba": int(rdMolDescriptors.CalcNumHBA(mol)),
        "rotatable_bonds": rotatable,
        "rings": rings,
        "aromatic_rings": aromatic_rings,
        "heavy_atoms": int(mol.GetNumHeavyAtoms()),
        "formal_charge": int(Chem.GetFormalCharge(mol)),
        "inchikey": inchikey,
        "qed": qed,
    }


_XML_HEADER_RE = re.compile(r"<\?xml[^>]*\?>\s*")


@lru_cache(maxsize=2048)
def render_molecule_svg(canonical: str, width: int, height: int) -> str:
    """Render a clean, transparent-background 2D structure as inline SVG."""
    mol = Chem.MolFromSmiles(canonical)
    if mol is None:
        raise ChemInputError("无法为所给分子生成结构图。")
    AllChem.Compute2DCoords(mol)

    drawer = rdMolDraw2D.MolDraw2DSVG(int(width), int(height))
    opts = drawer.drawOptions()
    opts.clearBackground = False
    opts.padding = 0.09
    opts.bondLineWidth = 2.0
    opts.minFontSize = 12 if width < 400 else 16
    opts.maxFontSize = 20 if width < 400 else 30
    opts.additionalAtomLabelPadding = 0.08

    rdMolDraw2D.PrepareAndDrawMolecule(drawer, mol)
    drawer.FinishDrawing()
    svg = drawer.GetDrawingText()
    svg = _XML_HEADER_RE.sub("", svg).replace("<!-- END OF HEADER -->", "").strip()
    # Accessibility hook; keeps RDKit's own namespace/attributes intact.
    if svg.startswith("<svg"):
        svg = svg.replace(
            "<svg",
            "<svg role='img' aria-label='二维化学结构式' focusable='false'",
            1,
        )
    return svg


# --------------------------------------------------------------------------- #
# Predictor lifecycle + prediction cache
# --------------------------------------------------------------------------- #
_predictor = None
_predictor_error: Optional[str] = None
_predictor_load_lock = threading.Lock()
_predictor_infer_lock = threading.Lock()

_pred_cache: "OrderedDict[tuple, dict]" = OrderedDict()
_pred_cache_lock = threading.Lock()
PRED_CACHE_MAX = 256


def get_predictor():
    global _predictor, _predictor_error
    if _predictor is not None:
        return _predictor
    with _predictor_load_lock:
        if _predictor is None:
            try:
                if not (BUNDLE_DIR / "src" / "web_inference.py").is_file():
                    raise FileNotFoundError(f"未找到推理包：{BUNDLE_DIR}")
                from web_inference import Predictor  # type: ignore

                _predictor = Predictor()
                _predictor_error = None
            except Exception as exc:  # pragma: no cover - environment dependent
                _predictor_error = f"{type(exc).__name__}: {exc}"
                logger.exception("Failed to load BondProvenance predictor")
                raise
    return _predictor


def predict_raw(predictor, canonical: str, role: str, top_k: int) -> tuple[dict, bool]:
    """Return (bundle prediction dict, cache_hit). Thread-safe."""
    key = (canonical, role, int(top_k))
    with _pred_cache_lock:
        cached = _pred_cache.get(key)
        if cached is not None:
            _pred_cache.move_to_end(key)
            return cached, True
    with _predictor_infer_lock:
        raw = predictor.predict(canonical, role=role, top_k=int(top_k))
    with _pred_cache_lock:
        _pred_cache[key] = raw
        _pred_cache.move_to_end(key)
        while len(_pred_cache) > PRED_CACHE_MAX:
            _pred_cache.popitem(last=False)
    return raw, False


# --------------------------------------------------------------------------- #
# Known reaction knowledge base (enzyme -> substrate/product pairs)
# --------------------------------------------------------------------------- #
_rxn_kb = None
_rxn_kb_failed = False
_rxn_kb_error: Optional[str] = None
_rxn_kb_lock = threading.Lock()


def get_reaction_kb(optional: bool = True):
    """Load data/reaction_kb.json once. Returns None (and logs) if unavailable."""
    global _rxn_kb, _rxn_kb_failed, _rxn_kb_error
    if _rxn_kb is not None:
        return _rxn_kb
    if _rxn_kb_failed:
        return None
    with _rxn_kb_lock:
        if _rxn_kb is not None:
            return _rxn_kb
        if _rxn_kb_failed:
            return None
        try:
            if not REACTION_KB_PATH.is_file():
                raise FileNotFoundError(f"未找到反应知识库：{REACTION_KB_PATH}")
            _rxn_kb = ReactionKB(REACTION_KB_PATH)
            _rxn_kb_error = None
            logger.info("Reaction KB loaded: %s reactions, %s genes", len(_rxn_kb.reactions), _rxn_kb.n_genes)
        except Exception as exc:  # pragma: no cover - optional data file
            _rxn_kb_failed = True
            _rxn_kb_error = f"{type(exc).__name__}: {exc}"
            logger.exception("Failed to load reaction KB")
    return _rxn_kb


def kb_status() -> dict:
    kb = get_reaction_kb()
    if kb is None:
        return {"available": False, "n_reactions": 0, "n_genes": 0, "version": None, "sources": [], "error": _rxn_kb_error}
    return {
        "available": True,
        "n_reactions": len(kb.reactions),
        "n_genes": kb.n_genes,
        "version": kb.version,
        "sources": kb.sources,
    }


KB_MOL_SVG_W = 240
KB_MOL_SVG_H = 150


def _enrich_kb_molecule(entry: dict, qconn: Optional[str] = None, force_svg: bool = False) -> dict:
    """Return a copy of a KB molecule entry with is_query + optional inline SVG."""
    out = dict(entry)
    is_query = bool(qconn and entry.get("conn") == qconn)
    out["is_query"] = is_query
    svg = None
    if not is_query and (force_svg or not entry.get("cofactor")):
        try:
            svg = render_molecule_svg(entry["smiles"], KB_MOL_SVG_W, KB_MOL_SVG_H)
        except Exception:
            svg = None
    out["svg"] = svg
    return out


def _enrich_kb_side(entries: list[dict], qconn: Optional[str], max_n: int = 8) -> list[dict]:
    out = []
    for entry in entries[:max_n]:
        out.append(_enrich_kb_molecule(entry, qconn=qconn))
    return out


def build_known_pairs_for_query(kb: ReactionKB, mol: Chem.Mol, role: str, out_items: list[dict], max_groups: int = 10) -> dict:
    qconn = mol_conn(mol)
    rank_by_gene = {it["gene"]: it["rank"] for it in out_items}
    raw = kb.query_matches(qconn, role, rank_by_gene=rank_by_gene, max_groups=max_groups)
    items = []
    for g in raw.get("items", []):
        partners = [
            _enrich_kb_molecule(m, qconn=qconn, force_svg=bool(g.get("partners_are_cofactors")))
            for m in g.get("partners", [])
        ]
        cofactors = [dict(m, is_query=False, svg=None) for m in g.get("cofactors", [])]
        items.append(
            {
                "partners": partners,
                "partners_are_cofactors": bool(g.get("partners_are_cofactors")),
                "cofactors": cofactors,
                "genes": list(g.get("genes", [])),
                "candidate_genes": list(g.get("candidate_genes", [])),
                "reaction_ids": list(g.get("reaction_ids", [])),
                "reaction_count": int(g.get("reaction_count", 0)),
                "sources": list(g.get("sources", [])),
                "pmids": list(g.get("pmids", [])),
            }
        )
    raw["items"] = items
    raw["note"] = (
        "来自 Rhea/UniProt（reviewed human）与 P450Rdb v2（Homo sapiens）的已知反应，按分子连接性（InChIKey 第一段）匹配；"
        "未收录不代表没有该反应，也不是本模型生成的产物结构。"
    )
    return raw


# --------------------------------------------------------------------------- #
# FastAPI app
# --------------------------------------------------------------------------- #
@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Load once at startup; keep serving the page even if loading fails.
    try:
        get_predictor()
    except Exception:
        pass
    try:
        get_reaction_kb()
    except Exception:
        pass
    yield


app = FastAPI(
    title="BondProvenance Web · 代谢酶候选预测工作台",
    version="1.0.0",
    description="在线绘制化学结构式，预测下游（底物）或上游（产物）方向的候选代谢酶。",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class RenderRequest(BaseModel):
    smiles: str = Field(..., max_length=MAX_SMILES_LEN, description="SMILES 字符串")
    width: int = Field(720, ge=240, le=1200)
    height: int = Field(420, ge=160, le=800)


class AnalyzeRequest(BaseModel):
    smiles: str = Field(..., max_length=MAX_SMILES_LEN, description="代谢物 SMILES")
    role: Literal["upstream", "downstream"] = Field(
        "downstream", description="downstream = 底物 -> 候选酶; upstream = 产物 -> 候选酶"
    )
    top_k: int = Field(10, ge=1, le=50, description="返回候选酶数量 (1-50)")


class PredictRequest(BaseModel):
    """Compatible with the original bundle /predict schema (role checked manually)."""

    smiles: str = Field(..., max_length=MAX_SMILES_LEN)
    role: str = Field("downstream")
    top_k: int = Field(10, ge=1, le=50)


def _require_predictor():
    try:
        return get_predictor()
    except Exception as exc:
        detail = _predictor_error or f"{type(exc).__name__}: {exc}"
        raise HTTPException(status_code=503, detail=f"模型未就绪：{detail}")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html; charset=utf-8")


@app.get("/health")
def health():
    p = _predictor
    if p is None:
        detail = _predictor_error or "模型仍在加载中"
        raise HTTPException(status_code=503, detail=detail)
    return {
        "status": "ok",
        "device": p.device,
        "n_genes": len(p.v15),
        "model_loaded": True,
        "bundle": str(BUNDLE_DIR),
        "weights": DEFAULT_GENE_WEIGHTS,
        "kb": kb_status(),
    }


@app.post("/api/render")
def api_render(req: RenderRequest):
    t0 = time.perf_counter()
    try:
        mol = parse_smiles(req.smiles)
        canonical = Chem.MolToSmiles(mol, isomericSmiles=True)
        info = molecule_info(mol, canonical)
        svg = render_molecule_svg(canonical, req.width, req.height)
    except ChemInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "valid": True,
        "smiles": canonical,
        "input_smiles": req.smiles,
        "molecule": info,
        "structure_svg": svg,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }


def _analyze_impl(smiles: str, role: str, top_k: int) -> dict:
    t0 = time.perf_counter()
    try:
        mol = parse_smiles(smiles)
    except ChemInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    canonical = Chem.MolToSmiles(mol, isomericSmiles=True)
    info = molecule_info(mol, canonical)
    predictor = _require_predictor()

    t_pred = time.perf_counter()
    raw, cached = predict_raw(predictor, canonical, role, top_k)
    infer_ms = (time.perf_counter() - t_pred) * 1000.0

    items = raw.get("top_k", [])
    scores = [float(it["score"]) for it in items]
    if scores:
        top_score, min_score = scores[0], min(scores)
        span = top_score - min_score
        out_items = []
        for idx, it in enumerate(items):
            if len(items) == 1 or span <= 1e-12:
                bar_pct = 100.0
            else:
                bar_pct = 12.0 + 88.0 * (float(it["score"]) - min_score) / span
            out_items.append(
                {
                    "rank": int(it["rank"]),
                    "gene": str(it["gene"]),
                    "score": float(it["score"]),
                    "bar_pct": round(float(bar_pct), 1),
                }
            )
    else:
        out_items = []

    # Known reaction knowledge base: attach per-gene counts + query-matched pairs.
    kb = get_reaction_kb()
    qconn = mol_conn(mol)
    if kb is not None:
        for it in out_items:
            it["known_reaction_count"] = kb.gene_count(it["gene"])
            it["known_query_reaction_count"] = kb.query_gene_match_count(it["gene"], qconn, role)
        known_pairs = build_known_pairs_for_query(kb, mol, role, out_items)
    else:
        for it in out_items:
            it["known_reaction_count"] = 0
            it["known_query_reaction_count"] = 0
        known_pairs = {
            "available": False,
            "query_role": role,
            "partner_role": "product" if role == "downstream" else "substrate",
            "total_groups": 0,
            "shown": 0,
            "items": [],
            "note": "反应知识库未加载。",
        }

    main_svg = render_molecule_svg(canonical, 720, 420)
    thumb_svg = render_molecule_svg(canonical, 340, 210)

    total_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "smiles": canonical,
        "input_smiles": smiles,
        "role": role,
        "top_k": out_items,
        "known_pairs": known_pairs,
        "kb": kb_status(),
        "molecule": info,
        "structure_svg": main_svg,
        "thumb_svg": thumb_svg,
        "inference_ms": round(infer_ms, 1),
        "elapsed_ms": round(total_ms, 1),
        "cached": bool(cached),
        "model": {
            "name": "BondProvenance 代谢酶预测",
            "n_genes": len(predictor.v15),
            "device": predictor.device,
            "weights": DEFAULT_GENE_WEIGHTS,
        },
        "note": raw.get(
            "note",
            "Scores are unnormalized geometric-fusion log-scores; higher is better; "
            "not calibrated probabilities or experimental conclusions.",
        ),
        "disclaimer_zh": (
            "score 为未归一化的几何融合 log-score，越高表示排序越靠前；"
            "不是校准概率，也不是实验或临床结论。"
        ),
    }


@app.post("/api/analyze")
def api_analyze(req: AnalyzeRequest):
    return _analyze_impl(req.smiles, req.role, req.top_k)


@app.get("/api/enzyme_reactions")
def api_enzyme_reactions(
    gene: str = Query(..., min_length=1, max_length=40, description="酶基因符号，如 CYP3A4"),
    query_smiles: Optional[str] = Query(None, max_length=MAX_SMILES_LEN, description="可选：当前查询分子"),
    role: Optional[Literal["upstream", "downstream"]] = Query(None, description="可选：当前预测方向"),
    limit: int = Query(8, ge=1, le=30),
    offset: int = Query(0, ge=0),
):
    """Known reaction pairs (substrates -> products) annotated to one enzyme."""
    gene = gene.strip()
    kb = get_reaction_kb()
    if kb is None:
        return {
            "available": False,
            "gene": gene,
            "total": 0,
            "offset": offset,
            "limit": limit,
            "items": [],
            "has_more": False,
            "query_role": role,
            "matches_query_total": 0,
            "note": "反应知识库未加载。",
        }

    qconn = None
    if query_smiles:
        try:
            qconn = mol_conn(parse_smiles(query_smiles))
        except ChemInputError:
            qconn = None

    res = kb.enzyme_reactions(gene, qconn=qconn, query_role=role, limit=limit, offset=offset)
    for item in res.get("items", []):
        item["substrates"] = _enrich_kb_side(item.get("substrates", []), qconn)
        item["products"] = _enrich_kb_side(item.get("products", []), qconn)
        item["note"] = "已知反应配对来自数据库收录，不是本模型对反应结果的预测。"
    res["note"] = (
        "来自 Rhea/UniProt（reviewed human）与 P450Rdb v2（Homo sapiens）的已知酶-反应记录；"
        "优先展示包含查询分子的反应。数据库未收录不代表该酶没有催化功能。"
    )
    res["query_conn"] = qconn
    return res


@app.post("/predict")
def predict_compat(req: PredictRequest):
    """Keeps the original bundle API contract (smiles + role + top_k -> ranked genes)."""
    if req.role not in ("upstream", "downstream"):
        raise HTTPException(status_code=400, detail="role must be 'upstream' or 'downstream'")
    try:
        mol = parse_smiles(req.smiles)
    except ChemInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    canonical = Chem.MolToSmiles(mol, isomericSmiles=True)
    predictor = _require_predictor()
    raw, _cached = predict_raw(predictor, canonical, req.role, req.top_k)
    return copy.deepcopy(raw)


if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("BP_HOST", "127.0.0.1")
    port = int(os.environ.get("BP_PORT", "8000"))
    uvicorn.run("app:app", host=host, port=port, workers=1, reload=False)
