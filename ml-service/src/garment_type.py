"""Garment-type signal: hierarchical taxonomy similarity + query type inference.

Replaces the earlier keyword tokenizer (kurta/saree/... lists written for a different dataset).
The catalog has a 3-level taxonomy: master_category > sub_category > category (articleType),
e.g. Apparel > Topwear > Tshirts. For a query we:
  1. use its own labels if it is a known catalog item (only for "similar items"), or
  2. INFER them from its CLIP nearest neighbours by similarity-weighted voting
     (uploaded photos have no labels; evaluation also uses this path, so the query's own
     ground-truth label is never used to rank results).
Type similarity: same articleType 1.0, same sub_category 0.6, same master_category 0.25, else 0.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SAME_ARTICLE, SAME_SUB, SAME_MASTER = 1.0, 0.6, 0.25


@dataclass(frozen=True)
class TypeGuess:
    category: int  # integer codes into the catalog's category vocab (-1 = unknown)
    sub_category: int
    master_category: int
    confidence: float  # vote share of the winning sub_category

    def as_dict(self, vocab: dict[str, list[str]]) -> dict:
        def name(level: str, code: int) -> str | None:
            return vocab[level][code] if code >= 0 else None

        return {
            "category": name("category", self.category),
            "sub_category": name("sub_category", self.sub_category),
            "master_category": name("master_category", self.master_category),
            "confidence": round(self.confidence, 3),
        }


def infer_type(
    neighbour_sims: np.ndarray,
    neighbour_idx: np.ndarray,
    codes: dict[str, np.ndarray],
) -> TypeGuess:
    """Similarity-weighted vote over the top-k CLIP neighbours."""
    if len(neighbour_idx) == 0:
        return TypeGuess(-1, -1, -1, 0.0)
    w = np.maximum(neighbour_sims, 0) + 1e-6

    def vote(level: str) -> tuple[int, float]:
        labels = codes[level][neighbour_idx]
        tally = np.bincount(labels, weights=w)
        best = int(tally.argmax())
        return best, float(tally[best] / w.sum())

    sub, conf = vote("sub_category")
    # pick article/master consistent with the winning sub_category
    in_sub = codes["sub_category"][neighbour_idx] == sub
    art_labels = codes["category"][neighbour_idx][in_sub]
    art = int(np.bincount(art_labels, weights=w[in_sub]).argmax())
    master = int(codes["master_category"][neighbour_idx][in_sub][0])
    return TypeGuess(art, sub, master, conf)


def type_similarity(guess: TypeGuess, codes: dict[str, np.ndarray], idx: np.ndarray | slice) -> np.ndarray:
    """Vectorised hierarchical similarity between the query type and candidates `idx`."""
    cat, sub, mas = codes["category"][idx], codes["sub_category"][idx], codes["master_category"][idx]
    out = np.zeros(len(cat), dtype=np.float32)
    out[mas == guess.master_category] = SAME_MASTER
    out[sub == guess.sub_category] = SAME_SUB
    out[cat == guess.category] = SAME_ARTICLE
    return out


def type_mask(
    guess: TypeGuess, codes: dict[str, np.ndarray], idx: np.ndarray | slice, min_confidence: float = 0.5
) -> np.ndarray:
    """Hard filter: drop candidates from a different sub_category when the guess is confident.

    Low-confidence guesses (ambiguous photos) disable the filter instead of hiding good results.
    """
    sub = codes["sub_category"][idx]
    if guess.sub_category < 0 or guess.confidence < min_confidence:
        return np.ones(len(sub), dtype=bool)
    return sub == guess.sub_category
