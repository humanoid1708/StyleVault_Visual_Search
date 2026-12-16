"""Ranking metrics for retrieval evaluation (unit tested in tests/test_metrics.py).

Ground truth comes from the catalog's own labels, graded:
    2 = same article type AND same base colour   (e.g. navy shirt -> navy shirt)
    1 = same article type, different colour       (navy shirt -> white shirt)
    0 = different article type                    (navy shirt -> navy jeans)

Why not Recall@10? A query like "Tshirts" has ~7,000 relevant items; recall@10 would be
~0.001 for every method and say nothing. For "find similar items" UX what matters is how
clean the first screen of results is -> precision / AP / nDCG at 10.
"""

from __future__ import annotations

import numpy as np


def precision_at_k(rel: np.ndarray, k: int = 10) -> float:
    """rel: binary relevance of the ranked list."""
    return float(np.mean(rel[:k])) if len(rel) else 0.0


def average_precision_at_k(rel: np.ndarray, n_relevant: int, k: int = 10) -> float:
    """AP@k normalised by min(n_relevant, k) so a perfect top-k scores 1.0."""
    rel = np.asarray(rel[:k], dtype=float)
    denom = min(n_relevant, k)
    if denom == 0:
        return 0.0
    hits = np.cumsum(rel)
    precisions = hits / (np.arange(len(rel)) + 1)
    return float(np.sum(precisions * rel) / denom)


def dcg(grades: np.ndarray) -> float:
    g = np.asarray(grades, dtype=float)
    return float(np.sum((2.0**g - 1) / np.log2(np.arange(len(g)) + 2)))


def ndcg_at_k(grades: np.ndarray, n_grade2: int, n_grade1: int, k: int = 10) -> float:
    """Graded nDCG@k; the ideal list is built from how many 2s and 1s exist in the catalog."""
    ideal = [2] * min(n_grade2, k)
    ideal += [1] * min(n_grade1, k - len(ideal))
    idcg = dcg(np.array(ideal))
    return dcg(np.asarray(grades[:k])) / idcg if idcg > 0 else 0.0


def summarize(per_query: list[dict]) -> dict:
    keys = per_query[0].keys()
    return {k: round(float(np.mean([q[k] for q in per_query])), 4) for k in keys}


def score_ranking(
    ranked_rows: np.ndarray,
    q_row: int,
    category: np.ndarray,
    colour: np.ndarray,
    cat_counts: np.ndarray,
    cat_colour_counts: dict,
    k: int = 10,
    query_in_catalog: bool = True,
) -> dict:
    """All metrics for one query's ranked list.

    query_in_catalog=True for image->image queries (the item itself is excluded from results,
    so it is not counted as an available relevant item); False for text queries.
    """
    own = 1 if query_in_catalog else 0
    same_cat = category[ranked_rows] == category[q_row]
    same_col = colour[ranked_rows] == colour[q_row]
    grades = same_cat.astype(int) + (same_cat & same_col).astype(int)
    n_cat = int(cat_counts[category[q_row]]) - own
    n2 = int(cat_colour_counts[(category[q_row], colour[q_row])]) - own
    return {
        "P@10_type": precision_at_k(same_cat, k),
        "P@10_type+colour": precision_at_k(same_cat & same_col, k),
        "mAP@10": average_precision_at_k(same_cat, n_cat, k),
        "nDCG@10": ndcg_at_k(grades, n2, n_cat - n2, k),
        "Hit@1": float(same_cat[0]) if len(same_cat) else 0.0,
    }
