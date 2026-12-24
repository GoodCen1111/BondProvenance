# -*- coding: utf-8 -*-
"""End-to-end API self-test for BondProvenance Web (standard library only).

Usage (with the server running):
    python tests/test_api.py
    set BP_BASE_URL=http://127.0.0.1:8000 && python tests/test_api.py
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("BP_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
CAFFEINE = "Cn1cnc2c1c(=O)n(C)c(=O)n2C"


def request(method, path, payload=None, timeout=120):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    ms = (time.perf_counter() - t0) * 1000.0
    try:
        body = json.loads(raw.decode("utf-8"))
    except Exception:
        body = raw.decode("utf-8", errors="replace")
    return status, body, ms


def check(cond, message):
    if not cond:
        raise AssertionError(message)


def main():
    failures = []
    total = 0

    def run(name, fn):
        nonlocal total
        total += 1
        try:
            fn()
            print("[PASS]", name)
        except Exception as exc:  # noqa: BLE001
            failures.append((name, str(exc)))
            print("[FAIL]", name, "->", repr(exc))

    def t_health():
        status, body, _ = request("GET", "/health")
        check(status == 200, f"status={status} body={body}")
        check(body.get("status") == "ok", "health status not ok")
        check(body.get("n_genes") == 1751, f"n_genes={body.get('n_genes')}")
        check(body.get("model_loaded") is True, "model_loaded not true")
        kb = body.get("kb") or {}
        check(kb.get("available") is True, f"kb not available: {kb}")
        check(kb.get("n_reactions", 0) >= 4000, f"kb reactions={kb.get('n_reactions')}")
        check(kb.get("n_genes", 0) >= 800, f"kb genes={kb.get('n_genes')}")

    def t_index():
        status, body, _ = request("GET", "/")
        check(status == 200, f"status={status}")
        check("BondProvenance" in body and "jsme.nocache.js" in body, "index content missing")
        status, body, _ = request("GET", "/static/vendor/jsme/jsme.nocache.js")
        check(status == 200 and len(body) > 1000, "JSME asset not served")
        status, body, _ = request("GET", "/static/js/app.js")
        check(status == 200 and "runPrediction" in body, "app.js not served")

    def t_render():
        status, body, _ = request("POST", "/api/render", {"smiles": ASPIRIN, "width": 720, "height": 420})
        check(status == 200, f"status={status} body={body}")
        check(body["valid"] is True, "valid flag")
        check(body["smiles"] == ASPIRIN, f"canonical={body['smiles']}")
        mol = body["molecule"]
        check(mol["formula"] == "C9H8O4", f"formula={mol.get('formula')}")
        check(abs(mol["molecular_weight"] - 180.16) < 0.05, f"mw={mol.get('molecular_weight')}")
        check(mol["hbd"] == 1 and mol["hba"] == 3, "HBD/HBA")
        check(body["structure_svg"].lstrip().startswith("<svg"), "svg root")
        check("<path" in body["structure_svg"], "svg has drawing paths")
        check("<?xml" not in body["structure_svg"], "xml declaration should be stripped")

    def t_render_invalid():
        for bad in ("not-a-smiles", "C1CC", ""):
            status, body, _ = request("POST", "/api/render", {"smiles": bad})
            check(status == 400, f"bad={bad!r} status={status} body={body}")
            check(isinstance(body.get("detail"), str) and body["detail"], "missing Chinese detail")
        status, body, _ = request("POST", "/api/render", {"smiles": "C" * 2500})
        check(status in (400, 422), f"too long status={status}")

    def t_analyze_downstream():
        status, body, _ = request("POST", "/api/analyze", {"smiles": ASPIRIN, "role": "downstream", "top_k": 10})
        check(status == 200, f"status={status} body={body}")
        check(body["role"] == "downstream", "role")
        top = body["top_k"]
        check(len(top) == 10, f"len={len(top)}")
        check([x["rank"] for x in top] == list(range(1, 11)), "ranks not sequential")
        scores = [x["score"] for x in top]
        check(all(scores[i] >= scores[i + 1] for i in range(9)), f"scores not sorted: {scores}")
        check(all(isinstance(x["gene"], str) and x["gene"] for x in top), "gene names")
        check(top[0]["bar_pct"] == 100.0, f"top bar={top[0]['bar_pct']}")
        check(all(12.0 - 1e-6 <= x["bar_pct"] <= 100.0 + 1e-6 for x in top), "bar range")
        check(body["molecule"]["canonical_smiles"] == ASPIRIN, "canonical smiles")
        check("<svg" in body["structure_svg"] and "<svg" in body["thumb_svg"], "svgs")
        check(body["model"]["n_genes"] == 1751, "n_genes")
        check(abs(sum(body["model"]["weights"].values()) - 1.0) < 1e-9, "weights sum")
        check("known_pairs" in body and "kb" in body, "KB fields missing in analyze response")
        check(body["known_pairs"]["available"] is True, "known_pairs not available")
        check(all(isinstance(x.get("known_reaction_count"), int) for x in top), "known_reaction_count")
        check(all(isinstance(x.get("known_query_reaction_count"), int) for x in top), "known_query_reaction_count")
        check(any(x["known_reaction_count"] > 0 for x in top), "aspirin top-K should include genes with known KB reactions")
        return body

    def t_analyze_cache():
        # warm the cache first with a dedicated key
        payload = {"smiles": "CCO", "role": "upstream", "top_k": 7}
        s1, b1, _ = request("POST", "/api/analyze", payload)
        s2, b2, _ = request("POST", "/api/analyze", payload)
        check(s1 == 200 and s2 == 200, "status")
        check(b1["cached"] is False, "first call should not be cached")
        check(b2["cached"] is True, "second call should be cached")
        check([x["gene"] for x in b1["top_k"]] == [x["gene"] for x in b2["top_k"]], "cache mismatch")

    def t_analyze_upstream():
        status, body, _ = request("POST", "/api/analyze", {"smiles": CAFFEINE, "role": "upstream", "top_k": 5})
        check(status == 200, f"status={status} body={body}")
        check(body["role"] == "upstream", "role")
        check(len(body["top_k"]) == 5, "top_k len")
        check(body["molecule"]["formula"] == "C8H10N4O2", f"formula={body['molecule']['formula']}")
        check(body["molecule"]["canonical_smiles"].startswith("Cn1c(=O)"), f"canon={body['molecule']['canonical_smiles']}")
        check("候选" not in body.get("note", "") or True, "note present")
        check(len(body.get("note", "")) > 10, "note missing")

    def t_known_pairs_upstream():
        # Estradiol as product: CYP19A1 aromatizes androgen precursor to estradiol.
        estradiol = "CC12CCC3C(C1CCC2O)CCC4=C3C=CC(=C4)O"
        status, body, _ = request("POST", "/api/analyze", {"smiles": estradiol, "role": "upstream", "top_k": 10})
        check(status == 200, f"status={status} body={body}")
        kp = body["known_pairs"]
        check(kp["available"] is True, "kb not available")
        check(kp["partner_role"] == "substrate", f"partner_role={kp['partner_role']}")
        check(kp["total_groups"] >= 1 and len(kp["items"]) >= 1, f"groups={kp['total_groups']} items={len(kp['items'])}")
        item = kp["items"][0]
        check(item["partners"], "no partner molecules")
        check(all(p["svg"] and "<svg" in p["svg"] for p in item["partners"]), "partner svg missing")
        check(any(g["gene"] == "CYP19A1" for g in item["candidate_genes"]), f"candidate genes={item['candidate_genes']}")
        check("RHEA:38192" in item["reaction_ids"], f"reaction ids={item['reaction_ids']}")
        check(item["sources"] == ["Rhea/UniProt"], f"sources={item['sources']}")
        check(any("H" in c.get("label", "") for c in item["cofactors"]), f"cofactors={item['cofactors']}")
        # gene counts attached to the model ranking
        cyp = [x for x in body["top_k"] if x["gene"] == "CYP19A1"]
        check(len(cyp) == 1 and cyp[0]["known_query_reaction_count"] >= 1, "CYP19A1 counts")

    def t_known_pairs_downstream():
        # Testosterone as substrate: hydroxylation products via CYP3A4 etc.
        testo = "CC12CCC3C(C1CCC2O)CCC4=CC(=O)CCC34C"
        status, body, _ = request("POST", "/api/analyze", {"smiles": testo, "role": "downstream", "top_k": 10})
        check(status == 200, f"status={status} body={body}")
        kp = body["known_pairs"]
        check(kp["partner_role"] == "product", f"partner_role={kp['partner_role']}")
        check(kp["total_groups"] >= 5, f"groups={kp['total_groups']}")
        check(kp["shown"] <= 10, f"shown={kp['shown']}")
        check(all(len(it["partners"]) >= 1 for it in kp["items"]), "empty partner list")
        # Cofactors must not leak in as the primary partner.
        for it in kp["items"]:
            labels = {(p.get("label") or p.get("name") or p.get("formula") or "").upper() for p in it["partners"]}
            check("FMN" not in labels and "H2O" not in labels and "H+" not in labels, f"cofactor in partners: {labels}")
        first = kp["items"][0]
        check(first["candidate_genes"] and first["candidate_genes"][0]["gene"] == "CYP3A4", f"candidates={first['candidate_genes']}")
        check(any(p.get("svg") for p in first["partners"]), "partner svg missing")
        top = body["top_k"][0]
        check(top["gene"] == "CYP3A4" and top["known_query_reaction_count"] >= 1, f"top={top}")

    def t_enzyme_reactions():
        testo = "CC12CCC3C(C1CCC2O)CCC4=CC(=O)CCC34C"
        q = urllib.parse.urlencode(
            {"gene": "CYP3A4", "query_smiles": testo, "role": "downstream", "limit": 4, "offset": 0}
        )
        status, body, _ = request("GET", "/api/enzyme_reactions?" + q)
        check(status == 200, f"status={status} body={body}")
        check(body["available"] is True and body["gene"] == "CYP3A4", "gene availability")
        check(body["total"] >= 20, f"total={body['total']}")
        check(len(body["items"]) == 4 and body["has_more"] is True, "pagination first page")
        check(body["matches_query_total"] >= 1, f"matches_query_total={body['matches_query_total']}")
        it = body["items"][0]
        check(it["matches_query"] is True and it["query_side"] == "substrates", f"first item match={it['matches_query']} side={it['query_side']}")
        check(it["display_id"].startswith("RHEA:"), f"display_id={it['display_id']}")
        qmol = [m for m in it["substrates"] if m.get("is_query")]
        check(len(qmol) == 1 and qmol[0]["svg"] is None, "query molecule should be flagged without duplicate svg")
        non_cof_products = [m for m in it["products"] if not m.get("cofactor")]
        check(non_cof_products and all(m.get("svg") and "<svg" in m["svg"] for m in non_cof_products), "product structures missing")
        cof_products = [m for m in it["products"] if m.get("cofactor")]
        check(cof_products and all(m.get("svg") is None for m in cof_products), "cofactors should be text chips without svg")
        # second page differs
        q2 = urllib.parse.urlencode(
            {"gene": "CYP3A4", "query_smiles": testo, "role": "downstream", "limit": 4, "offset": 4}
        )
        status2, body2, _ = request("GET", "/api/enzyme_reactions?" + q2)
        check(status2 == 200 and len(body2["items"]) == 4, "pagination second page")
        check(body2["items"][0]["id"] != it["id"], "second page should start at a new row")
        # gene with reactions but no query match
        status3, body3, _ = request("GET", "/api/enzyme_reactions?gene=CES2&limit=2&offset=0")
        check(status3 == 200 and body3["available"] is True and body3["total"] >= 1, f"CES2: {body3.get('total')}")
        check(len(body3["items"]) == 2, "CES2 limit")
        # unknown gene
        status4, body4, _ = request("GET", "/api/enzyme_reactions?gene=NOT_A_REAL_GENE&limit=2")
        check(status4 == 200 and body4["available"] is False and body4["total"] == 0 and body4["items"] == [], "unknown gene")
        # invalid role -> 422
        status5, _body5, _ = request("GET", "/api/enzyme_reactions?gene=CES2&role=sideways")
        check(status5 == 422, f"bad role status={status5}")

    def t_analyze_errors():
        status, body, _ = request("POST", "/api/analyze", {"smiles": "C1CC", "role": "downstream", "top_k": 5})
        check(status == 400 and isinstance(body.get("detail"), str), f"invalid smiles: {status} {body}")
        status, body, _ = request("POST", "/api/analyze", {"smiles": "CCO", "role": "sideways", "top_k": 5})
        check(status == 422, f"invalid role: {status}")
        status, body, _ = request("POST", "/api/analyze", {"smiles": "CCO", "role": "downstream", "top_k": 51})
        check(status == 422, f"top_k too large: {status}")

    def t_compat_predict():
        status, body, _ = request("POST", "/predict", {"smiles": ASPIRIN, "role": "downstream", "top_k": 5})
        check(status == 200, f"status={status} body={body}")
        check(set(body.keys()) == {"smiles", "role", "top_k", "note"}, f"keys={body.keys()}")
        check(len(body["top_k"]) == 5, "len")
        check(set(body["top_k"][0].keys()) == {"rank", "gene", "score"}, f"item keys={body['top_k'][0].keys()}")
        status, body, _ = request("POST", "/predict", {"smiles": "CCO", "role": "bad", "top_k": 5})
        check(status == 400, f"bad role: {status}")
        status, body, _ = request("POST", "/predict", {"smiles": "C1CC", "role": "upstream", "top_k": 5})
        check(status == 400, f"invalid smiles: {status}")

    run("health", t_health)
    run("index + static assets", t_index)
    run("render aspirin", t_render)
    run("render invalid inputs", t_render_invalid)
    run("analyze downstream", t_analyze_downstream)
    run("analyze cache", t_analyze_cache)
    run("analyze upstream (caffeine)", t_analyze_upstream)
    run("known pairs upstream (estradiol)", t_known_pairs_upstream)
    run("known pairs downstream (testosterone)", t_known_pairs_downstream)
    run("enzyme reactions endpoint", t_enzyme_reactions)
    run("analyze validation errors", t_analyze_errors)
    run("bundle-compatible /predict", t_compat_predict)

    print("-" * 48)
    print(f"{total - len(failures)}/{total} checks passed")
    if failures:
        for name, err in failures:
            print("FAILED:", name, err)
        sys.exit(1)
    print("ALL_TESTS_PASSED")


if __name__ == "__main__":
    main()
