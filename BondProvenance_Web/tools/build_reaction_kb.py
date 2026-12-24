# -*- coding: utf-8 -*-
"""Build the enzyme -> known reaction-pair knowledge base for BondProvenance Web.

Sources (all already present in the workspace; nothing is downloaded):
  1. BondProvenance_MetabolicEnzyme_Lean_20261221/data/v13_source/human_reaction_v13_uniprot_evidence.tsv
     + data/v5_core_raw/rhea-reaction-smiles.tsv
  2. .../data/v10_curated_evidence/rhea_global_strict_evidence.tsv
     joined with V5 .../dataset_v9/raw/uniprot_reviewed_human_rhea_2026_04.tsv
  3. V5 .../dataset_v11/raw/p450rdb_v2_reactions.csv (Homo sapiens rows, Txid 9606)

Output:
  BondProvenance_Web/data/reaction_kb.json

Each output reaction record:
  {
    "id": "RHEA:17562" | "P450RDB:123",
    "gene": "ACHE",
    "source": "UniProt/Rhea" | "Rhea/UniProt" | "P450Rdb v2",
    "pmids": ["..."],
    "substrates": [{"smiles","conn","formula","cofactor"?,"label"?,"name"?}, ...],
    "products":   [...]
  }

"conn" is the first InChIKey block (connectivity layer, ignores stereo/protonation).
Cofactor/currency metabolites stay in the record (so equations remain complete)
but are flagged so the website can show the main organic partner first.

Usage:
  python tools/build_reaction_kb.py
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from rdkit import Chem, RDLogger
from rdkit.Chem import rdMolDescriptors

RDLogger.DisableLog("rdApp.*")

WEB_DIR = Path(__file__).resolve().parent.parent
WORKSPACE = WEB_DIR.parent

# Connectivity blocks (InChIKey first block) of common cofactors / currency metabolites.
# Verified against the frequency table of the Rhea human reaction partners.
CURRENCY_KEYS = {
    "XLYOFNOQVPJJNP",  # H2O
    "GPRLSGONYQIRFK",  # H+
    "RGJOEKWQDUBAIZ",  # CoA
    "MYMOFIZGZYHOMD",  # O2
    "ZKHQWZAMYRWXGA",  # ATP
    "BAWFJGJZGIEFAR",  # NAD+
    "CURLTUGMZLYLDI",  # CO2
    "NBIIXXVUZAFLBC",  # phosphate
    "ANKZYBDXHMZBDK",  # FMN (older connectivity key)
    "FVTCRASFADXXNN",  # FMN
    "MAGIRAZQQVQNKP",  # [2Fe-2S]1+
    "XSOVBBGAMBLACL",  # [2Fe-2S]2+
    "XPPKVPWEQAFLFU",  # PPi
    "XTWYTFMLZFPYCI",  # ADP
    "UDMBCSSLTHHNCD",  # AMP
    "YTNIXZGTHTVJBW",  # riboflavin phosphate / FMN form
    "ACFIXJIJDZMPPO",  # NADP+
    "XJLXINKUBYWONI",  # NADPH
    "BOPGDPNILDQYTO",  # NADH
    "YPZRHBJKEMOYQH",  # FAD
    "YPZRWBKMTBYPTK",  # GSSG
    "XCCTYIAWTASOJW",  # UDP
    "RWSXRVCMGQZWBV",  # GSH
    "QGZKDVFQNNGYKY",  # NH4+
    "MHAJPDPJQMAIIY",  # H2O2
    "GACDQMDRPRGCTN",  # APS / PAPS-related nucleotide sulfate
    "HDYANYHVCAPMJV",  # UDP-glucuronic acid
    "IMGVNJNCCGXBHD",  # UDP-sugar nucleotide
}

CURRENCY_LABELS = {
    "XLYOFNOQVPJJNP": "H2O",
    "GPRLSGONYQIRFK": "H+",
    "RGJOEKWQDUBAIZ": "CoA",
    "MYMOFIZGZYHOMD": "O2",
    "ZKHQWZAMYRWXGA": "ATP",
    "BAWFJGJZGIEFAR": "NAD+",
    "CURLTUGMZLYLDI": "CO2",
    "NBIIXXVUZAFLBC": "phosphate",
    "ANKZYBDXHMZBDK": "FMN",
    "YTNIXZGTHTVJBW": "FMNH2",
    "FVTCRASFADXXNN": "FMN",
    "XPPKVPWEQAFLFU": "PPi",
    "XTWYTFMLZFPYCI": "ADP",
    "UDMBCSSLTHHNCD": "AMP",
    "ACFIXJIJDZMPPO": "NADP+",
    "XJLXINKUBYWONI": "NADPH",
    "BOPGDPNILDQYTO": "NADH",
    "YPZRHBJKEMOYQH": "FAD",
    "YPZRWBKMTBYPTK": "GSSG",
    "XCCTYIAWTASOJW": "UDP",
    "RWSXRVCMGQZWBV": "GSH",
    "QGZKDVFQNNGYKY": "NH4+",
    "MHAJPDPJQMAIIY": "H2O2",
    "FVTCRASFADXXNN": "FMN",
    "MAGIRAZQQVQNKP": "[2Fe-2S]1+",
    "XSOVBBGAMBLACL": "[2Fe-2S]2+",
    "HDYANYHVCAPMJV": "UDP-glucuronic acid",
}

# Names used as cofactors / counter-species in P450Rdb columns (excluded from pairs).
P450_COFACTOR_NAMES = {
    "fmn", "fmnh2", "h2o", "water", "h+", "o2", "[2fe-2s]1+", "[2fe-2s]2+",
    "formate", "nadp+", "nadph", "nad+", "nadh", "fad", "fadh2", "h2o2",
}

EXTRA_CURRENCY_CACHE: set[str] = set()

# Extra small ions / currency molecules (keys computed through RDKit).
EXTRA_CURRENCY_SMILES = [
    "[Na+]", "[K+]", "[Cl-]", "[Mg+2]", "[Ca+2]", "[Zn+2]", "[Fe+2]", "[Fe+3]",
    "[Cu+2]", "[Mn+2]", "[OH-]", "[O-]", "[H][H]", "OO", "N", "O=S(=O)(O)O",
]


def _conn(mol: Chem.Mol) -> str:
    try:
        key = Chem.MolToInchiKey(mol)
        if key:
            return key.split("-")[0]
    except Exception:
        pass
    return Chem.MolToSmiles(mol, isomericSmiles=True)


def _extra_currency() -> set[str]:
    out = set()
    for smi in EXTRA_CURRENCY_SMILES:
        m = Chem.MolFromSmiles(smi)
        if m is not None:
            out.add(_conn(m))
    return out


def _has_dummy(mol: Chem.Mol) -> bool:
    return any(atom.GetAtomicNum() == 0 for atom in mol.GetAtoms())


def mol_entry(raw_smiles: str, name: str | None = None) -> dict | None:
    """Parse a SMILES into a compact molecule entry; reject dummies/invalids."""
    if not raw_smiles:
        return None
    raw = raw_smiles.strip()
    if not raw or "*" in raw:
        return None
    mol = Chem.MolFromSmiles(raw)
    if mol is None or mol.GetNumAtoms() == 0 or _has_dummy(mol):
        return None
    try:
        smiles = Chem.MolToSmiles(mol, isomericSmiles=True)
    except Exception:
        return None
    conn = _conn(mol)
    try:
        formula = rdMolDescriptors.CalcMolFormula(mol)
    except Exception:
        formula = ""
    entry = {"smiles": smiles, "conn": conn, "formula": formula}
    if conn in CURRENCY_KEYS:
        entry["cofactor"] = True
        label = CURRENCY_LABELS.get(conn)
        if label:
            entry["label"] = label
    elif conn in EXTRA_CURRENCY_CACHE:
        entry["cofactor"] = True
    # Tautomer/variant keys of flavin cofactors that are not caught by CURRENCY_KEYS.
    if not entry.get("cofactor") and formula:
        if formula.startswith("C17H21N4O9P"):
            entry["cofactor"] = True
            entry["label"] = "FMNH2"
        elif formula.startswith("C17H18N4O9P"):
            entry["cofactor"] = True
            entry["label"] = "FMN"
    if name:
        clean = str(name).strip()
        if clean and clean not in ("/", "-", "NA", "N/A", "None"):
            entry["name"] = clean[:160]
    return entry


def parse_reaction_smiles(rx: str) -> tuple[list[dict], list[dict]] | None:
    """Parse an oriented reaction SMILES 'left>>right' into substrate/product entries."""
    if not rx or ">>" not in rx:
        return None
    left, right = rx.split(">>", 1)
    sides = []
    for side in (left, right):
        entries = []
        seen = set()
        for part in side.split("."):
            ent = mol_entry(part)
            if ent is None:
                return None  # keep only fully concrete reactions (no generic R-groups)
            if ent["conn"] in seen:
                continue
            seen.add(ent["conn"])
            entries.append(ent)
        sides.append(entries)
    if not sides[0] or not sides[1]:
        return None
    return sides[0], sides[1]


def load_vocab(path: Path) -> set[str]:
    with io.open(path, encoding="utf-8") as f:
        return set(json.load(f))


def load_rhea_smiles(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    with io.open(path, encoding="utf-8") as f:
        for line in f:
            if "\t" not in line:
                continue
            rid, smi = line.rstrip("\n").split("\t", 1)
            out[rid.strip()] = smi.strip()
    return out


def load_uniprot_to_gene(path: Path, vocab: set[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    with io.open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            gene = (row.get("Gene Names (primary)") or "").strip()
            acc = (row.get("Entry") or "").strip()
            if acc and gene and gene in vocab:
                mapping[acc] = gene
    return mapping


def _dedupe_entries(entries: list[dict]) -> list[dict]:
    seen = set()
    out = []
    for e in entries:
        if e["conn"] in seen:
            continue
        seen.add(e["conn"])
        out.append(e)
    return out


class KBuilder:
    def __init__(self):
        self.records: dict[tuple, dict] = {}

    def add(self, gene: str, rid: str, source: str, substrates: list[dict], products: list[dict],
            pmids: list[str] | None = None, names: dict | None = None):
        if rid.startswith("RHEA:"):
            # Each oriented Rhea id defines one reaction; merge duplicate entries from
            # the ECO:0000269 evidence table and the global strict-equation table.
            key = (gene, rid)
        else:
            key = (
                gene,
                rid,
                tuple(sorted(e["conn"] for e in substrates)),
                tuple(sorted(e["conn"] for e in products)),
            )
        rec = self.records.get(key)
        if rec is None:
            rec = {
                "id": rid,
                "gene": gene,
                "source": source,
                "pmids": [],
                "substrates": _dedupe_entries(substrates),
                "products": _dedupe_entries(products),
            }
            self.records[key] = rec
        for p in pmids or []:
            p = str(p).strip()
            if p and p not in rec["pmids"]:
                rec["pmids"].append(p)

    def merge_source_labels(self):
        # Records merged from evidence + global strict keep whichever source was first;
        # normalize both Rhea labels to "Rhea/UniProt".
        for rec in self.records.values():
            if rec["source"] in ("UniProt/Rhea", "Rhea/UniProt", "Rhea (reviewed human)"):
                rec["source"] = "Rhea/UniProt"


def build_rhea_evidence(kb: KBuilder, evidence_path: Path, rhea_map: dict[str, str]):
    rows = 0
    added = 0
    with io.open(evidence_path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            rows += 1
            m = re.search(r"RHEA:(\d+)", row.get("records") or "")
            if not m:
                continue
            rid = m.group(1)
            rx = rhea_map.get(rid)
            if not rx:
                continue
            parsed = parse_reaction_smiles(rx)
            if parsed is None:
                continue
            subs, prods = parsed
            qconn = row["connectivity"]
            role = row["role"]
            if role == "upstream" and qconn not in {e["conn"] for e in prods}:
                continue
            if role == "downstream" and qconn not in {e["conn"] for e in subs}:
                continue
            pmids = re.findall(r"PMID:(\d+)", row.get("records") or "")
            kb.add(row["gene"], f"RHEA:{rid}", "Rhea/UniProt", subs, prods, pmids)
            added += 1
    return {"rows": rows, "added": added}


def build_rhea_global(kb: KBuilder, global_path: Path, uniprot_map: dict[str, str]):
    rows = 0
    mapped = 0
    added = 0
    with io.open(global_path, encoding="utf-8-sig", errors="replace", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            rows += 1
            gene = uniprot_map.get(row.get("uniprot", ""))
            if not gene:
                continue
            mapped += 1
            qconn = row.get("connectivity", "")
            role = row.get("role", "")
            rids = (row.get("rhea_ids") or "").split("|")
            eqs = (row.get("equations") or "").split("|")
            for idx, eq in enumerate(eqs):
                if not eq or ">>" not in eq:
                    continue
                parsed = parse_reaction_smiles(eq)
                if parsed is None:
                    continue
                subs, prods = parsed
                if role == "upstream":
                    if qconn not in {e["conn"] for e in prods}:
                        continue
                elif role == "downstream":
                    if qconn not in {e["conn"] for e in subs}:
                        continue
                else:
                    continue
                rid_raw = rids[idx].strip() if idx < len(rids) and rids[idx].strip() else (rids[0].strip() if rids else "")
                rid = f"RHEA:{rid_raw}" if rid_raw else "RHEA:unknown"
                kb.add(gene, rid, "Rhea/UniProt", subs, prods, [])
                added += 1
    return {"rows": rows, "mapped_human": mapped, "added": added}


def build_p450(kb: KBuilder, p450_path: Path):
    raw = p450_path.read_bytes().decode("gb18030", errors="replace")
    rows = list(csv.DictReader(raw.splitlines()))
    human = [r for r in rows if str(r.get("Txid", "")).strip() == "9606"]
    # Pairs already covered by Rhea primary (non-cofactor) substrate/product pairs.
    covered: set[tuple[str, str, str]] = set()
    for rec in kb.records.values():
        ps = [e["conn"] for e in rec["substrates"] if not e.get("cofactor")]
        pp = [e["conn"] for e in rec["products"] if not e.get("cofactor")]
        if not ps or not pp:
            continue
        for sc in ps:
            for pc in pp:
                covered.add((rec["gene"], sc, pc))

    pair_pmids: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    added = 0
    for idx, row in enumerate(human):
        gene = (row.get("Symbol") or "").strip()
        if not gene:
            continue
        subs = []
        for i in range(1, 5):
            sub_name = (row.get(f"Substrate{i}") or "").strip()
            if sub_name.lower() in P450_COFACTOR_NAMES:
                continue
            ent = mol_entry(row.get(f"sub_Smiles{i}") or "", sub_name)
            if ent is None or ent.get("cofactor"):
                continue
            subs.append(ent)
        prods = []
        for i in range(1, 7):
            prod_name = (row.get(f"Product{i}") or "").strip()
            if prod_name.lower() in P450_COFACTOR_NAMES:
                continue
            ent = mol_entry(row.get(f"pro_Smiles{i}") or "", prod_name)
            if ent is None or ent.get("cofactor"):
                continue
            prods.append(ent)
        if not subs or not prods:
            continue
        raw_pmid = (row.get("PMID") or "").replace(",", ";").replace(" ", ";")
        pmids = [p.strip() for p in raw_pmid.split(";") if p.strip().isdigit()]
        for s in subs:
            for p in prods:
                if s["conn"] == p["conn"]:
                    continue
                key = (gene, s["conn"], p["conn"])
                if key in covered:
                    continue
                if key not in pair_pmids:
                    pair_pmids[key] = list(pmids)
                else:
                    for x in pmids:
                        if x not in pair_pmids[key]:
                            pair_pmids[key].append(x)
                kb.add(gene, f"P450RDB:{idx}", "P450Rdb v2", [s], [p], pmids)
                added += 1
    return {"rows": len(rows), "human_rows": len(human), "added": added}


def main():
    global EXTRA_CURRENCY_CACHE
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", default=str(WORKSPACE / "BondProvenance_Web_Bundle_20261222"))
    ap.add_argument("--lean-data", default=str(WORKSPACE / "BondProvenance_MetabolicEnzyme_Lean_20261221" / "data"))
    ap.add_argument("--v5-root", default=str(WORKSPACE / "V5_代谢酶模型归档_20261218" / "BondProvenance_Transformer"))
    ap.add_argument("--out", default=str(WEB_DIR / "data" / "reaction_kb.json"))
    args = ap.parse_args()

    EXTRA_CURRENCY_CACHE = _extra_currency()
    bundle = Path(args.bundle)
    lean_data = Path(args.lean_data)
    v5 = Path(args.v5_root)
    out_path = Path(args.out)

    vocab = load_vocab(bundle / "data" / "vocab_genes_v15.json")
    rhea_map = load_rhea_smiles(lean_data / "v5_core_raw" / "rhea-reaction-smiles.tsv")
    uniprot_map = load_uniprot_to_gene(
        v5 / "dataset_v9" / "raw" / "uniprot_reviewed_human_rhea_2026_04.tsv", vocab
    )

    kb = KBuilder()
    stats = {}
    stats["rhea_evidence"] = build_rhea_evidence(
        kb, lean_data / "v13_source" / "human_reaction_v13_uniprot_evidence.tsv", rhea_map
    )
    stats["rhea_global"] = build_rhea_global(
        kb, lean_data / "v10_curated_evidence" / "rhea_global_strict_evidence.tsv", uniprot_map
    )
    kb.merge_source_labels()
    stats["p450rdb"] = build_p450(kb, v5 / "dataset_v11" / "raw" / "p450rdb_v2_reactions.csv")

    reactions = sorted(kb.records.values(), key=lambda r: (r["gene"], r["id"]))
    # stable output fields
    for rec in reactions:
        rec["pmids"] = sorted(set(rec["pmids"]), key=lambda x: int(x) if x.isdigit() else x)
    genes = Counter(r["gene"] for r in reactions)
    sources = Counter(r["source"] for r in reactions)
    payload = {
        "version": "2026-12-22",
        "description": "Known enzyme-reaction pairs from Rhea/UniProt (human reviewed) and P450Rdb v2 (Homo sapiens).",
        "sources": ["Rhea/UniProt reviewed human (ECO:0000269 evidence + global strict equations)", "P450Rdb v2 Homo sapiens pairs"],
        "n_reactions": len(reactions),
        "n_genes": len(genes),
        "stats": {
            "by_source": dict(sources),
            "build": stats,
        },
        "reactions": reactions,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with io.open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    print("wrote", out_path, f"{out_path.stat().st_size / 1024 / 1024:.2f} MB")
    print("reactions:", len(reactions), "genes:", len(genes), "sources:", dict(sources))
    print("build stats:", json.dumps(stats, ensure_ascii=False))
    print("top genes:", genes.most_common(12))
    for probe in ("CES1", "CES2", "BCHE", "CYP1A2", "CYP3A4", "CYP2E1", "UGT2B7", "COMT"):
        print(f"  {probe}: {genes.get(probe, 0)}")


if __name__ == "__main__":
    main()
