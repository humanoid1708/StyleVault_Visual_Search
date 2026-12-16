"""
Offline retrieval evaluation + ablation + weight tuning on the full catalog.

    python evaluate.py                 # writes ../docs/benchmarks/eval_results.{json,md}

Protocol
  * 2,000 query products sampled at random (seed 42) from article types with >= 2 items,
    split into 1,000 VALIDATION (weight tuning) and 1,000 TEST (reported numbers).
  * Each query uses its stored image vectors; the query item itself is excluded from results.
  * The query's own labels are NEVER used for ranking: garment type is inferred from its CLIP
    neighbours exactly as for an uploaded photo. Labels are used only for scoring.
  * Relevance: 2 = same article type + colour, 1 = same article type, 0 otherwise.

Caveat (documented in the report): the catalog contains near-duplicate listings (same
product in several colours / sizes), which makes every method look better than on
real user photos. Relative comparisons between methods are what matter here.
"""

from __future__ import annotations

import itertools
import json
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch

from src.config import Weights, settings
from src.garment_type import infer_type, type_mask, type_similarity
from src.metrics import score_ranking, summarize
from src.retrieval import INFER_K, Catalog, HybridSearcher

OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "benchmarks"
K = 10
POOL = settings.candidate_pool
ORIG = Weights(0.44, 0.28, 0.16, 0.12)  # the weights the project shipped with


def main() -> None:
    t_start = time.perf_counter()
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    cat = Catalog.load(settings.artifacts_dir)
    N = len(cat)
    category = cat.codes["category"]
    colour = cat.meta["primary_color"].str.lower().to_numpy()
    cat_counts = np.bincount(category)
    cc_counts = Counter(zip(category.tolist(), colour.tolist()))

    rng = np.random.default_rng(42)
    eligible = np.flatnonzero(cat_counts[category] >= 2)
    queries = rng.choice(eligible, size=2000, replace=False)
    val_q, test_q = queries[:1000], queries[1000:]

    # GPU copies in fp32 (same precision as the production numpy path, so rankings match)
    C = torch.from_numpy(cat.clip).to(dev, torch.float32)
    COL = torch.from_numpy(cat.color.astype(np.float32)).to(dev)
    PAT = torch.from_numpy(cat.pattern.astype(np.float32)).to(dev)

    def components(rows: np.ndarray):
        """Full-catalog component scores for a batch of query rows (B, N) each, on CPU."""
        r = torch.from_numpy(rows).to(dev)
        s_clip = (C[r] @ C.T).float()
        s_col = (COL[r] @ COL.T).float()
        s_pat = (PAT[r] @ PAT.T).float()
        for s in (s_clip, s_col, s_pat):
            s[torch.arange(len(rows)), r] = -1e4  # exclude the query itself
        return s_clip.cpu().numpy(), s_col.cpu().numpy(), s_pat.cpu().numpy()

    def run(rows: np.ndarray, collect_pool: bool = False):
        """Rank every query with every fixed method; optionally keep pool tensors for tuning."""
        ranks = {m: [] for m in METHODS}
        pool_store = []
        for b in range(0, len(rows), 200):
            batch = rows[b : b + 200]
            s_clip, s_col, s_pat = components(batch)
            for i, q in enumerate(batch):
                sc, so, sp = s_clip[i], s_col[i], s_pat[i]
                order_clip = np.argsort(-sc)
                guess = infer_type(sc[order_clip[:INFER_K]], order_clip[:INFER_K], cat.codes)
                full = slice(None)
                t_full = type_similarity(guess, cat.codes, full)
                m_full = type_mask(guess, cat.codes, full)

                def top(score):
                    return np.argsort(-score)[:K]

                ranks["CLIP only"].append(order_clip[:K])
                ranks["Colour only"].append(top(so))
                ranks["Texture only"].append(top(sp))
                ranks["CLIP+colour+texture (old weights, no type)"].append(
                    top(ORIG.clip * sc + ORIG.color * so + ORIG.pattern * sp))
                hyb = ORIG.clip * sc + ORIG.color * so + ORIG.pattern * sp + ORIG.type * t_full
                ranks["Full hybrid, old weights, full scan"].append(top(np.where(m_full, hyb, -np.inf)))

                pool = order_clip[:POOL]
                comps = np.stack([sc[pool], so[pool], sp[pool], t_full[pool]], 1)
                pmask = m_full[pool]
                w = np.array(ORIG.as_tuple())
                ranks["Full hybrid, old weights, FAISS pool=1000 (production)"].append(
                    pool[np.argsort(-np.where(pmask, comps @ w, -np.inf))[:K]])
                if collect_pool:
                    pool_store.append((pool, comps.astype(np.float32), pmask))
        return ranks, pool_store

    def evaluate_ranks(rows, ranked_lists):
        return summarize([score_ranking(r, q, category, colour, cat_counts, cc_counts, K)
                          for q, r in zip(rows, ranked_lists)])

    # -------------------------------------------------------------- validation: tune weights
    print("ranking validation queries ...")
    _, val_pool = run(val_q, collect_pool=True)
    grid = [w for w in itertools.product(np.round(np.arange(0, 1.01, 0.1), 2), repeat=3)
            if sum(w) <= 1.0001]
    best, best_ndcg, tried = None, -1, 0
    for wc, wo, wp in grid:
        wt = round(1 - wc - wo - wp, 2)
        wvec = np.array([wc, wo, wp, wt])
        for hard in (True, False):
            lists = []
            for pool, comps, pmask in val_pool:
                s = comps @ wvec
                if hard:
                    s = np.where(pmask, s, -np.inf)
                lists.append(pool[np.argsort(-s)[:K]])
            tried += 1
            nd = evaluate_ranks(val_q, lists)["nDCG@10"]
            if nd > best_ndcg:
                best_ndcg, best = nd, (Weights(wc, wo, wp, wt), hard)
    print(f"grid search: {tried} configs, best val nDCG@10={best_ndcg:.4f} with {best}")

    # -------------------------------------------------------------- test: report
    print("ranking test queries ...")
    test_ranks, test_pool = run(test_q, collect_pool=True)
    bw, bhard = best
    tuned = []
    for pool, comps, pmask in test_pool:
        s = comps @ np.array(bw.as_tuple())
        if bhard:
            s = np.where(pmask, s, -np.inf)
        tuned.append(pool[np.argsort(-s)[:K]])
    test_ranks["Full hybrid, TUNED weights, pool=1000"] = tuned

    results = {name: evaluate_ranks(test_q, lists) for name, lists in test_ranks.items()}

    # -------------------------------------------------------------- sanity: eval == production code
    searcher = HybridSearcher(cat, embedder=None)
    agree = 0
    for q in test_q[:50]:
        prod = searcher.search_vectors(searcher.stored_vectors(q), K, exclude_rows=[q], weights=ORIG, pool=POOL,
                                       hard_filter=True)
        mine = test_ranks["Full hybrid, old weights, FAISS pool=1000 (production)"][list(test_q).index(q)]
        agree += [r["p_id"] for r in prod.results] == [int(cat.p_ids[i]) for i in mine]

    report = {
        "catalog_items": N,
        "article_types": int(len(cat_counts)),
        "queries": {"validation": len(val_q), "test": len(test_q)},
        "k": K,
        "candidate_pool": POOL,
        "model": cat.info.get("model"),
        "tuned_weights": {"clip": bw.clip, "color": bw.color, "pattern": bw.pattern, "type": bw.type,
                          "hard_type_filter": bhard, "validation_nDCG@10": round(best_ndcg, 4),
                          "configs_tried": tried},
        "production_code_agreement": f"{agree}/50 queries identical top-10 vs HybridSearcher.search_vectors",
        "results_test": results,
        "seconds": round(time.perf_counter() - t_start, 1),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "eval_results.json").write_text(json.dumps(report, indent=2))

    cols = list(next(iter(results.values())).keys())
    md = ["| Method | " + " | ".join(cols) + " |", "|---|" + "---|" * len(cols)]
    for name, r in results.items():
        md.append(f"| {name} | " + " | ".join(f"{r[c]:.3f}" for c in cols) + " |")
    (OUT_DIR / "eval_results.md").write_text(
        f"Test set: {len(test_q)} queries over {N:,} items, k={K}. "
        f"Tuned weights (validation set): CLIP {bw.clip}, colour {bw.color}, texture {bw.pattern}, "
        f"type {bw.type}, hard filter={bhard}.\n\n" + "\n".join(md) + "\n")
    print(json.dumps(report, indent=2))


METHODS = [
    "CLIP only",
    "Colour only",
    "Texture only",
    "CLIP+colour+texture (old weights, no type)",
    "Full hybrid, old weights, full scan",
    "Full hybrid, old weights, FAISS pool=1000 (production)",
]

if __name__ == "__main__":
    main()
