import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.index import build_faiss_index  # noqa: E402
from src.retrieval import TYPE_LEVELS, Catalog, HybridSearcher  # noqa: E402


@pytest.fixture
def tiny_catalog():
    """6 items: 3 shirts (2 blue, 1 red), 2 jeans, 1 shoe — with hand-made vectors."""
    rng = np.random.default_rng(0)
    meta = pd.DataFrame({
        "product_id": ["1", "2", "3", "4", "5", "6"],
        "product_name": ["Blue Shirt A", "Blue Shirt B", "Red Shirt", "Blue Jeans A", "Blue Jeans B", "Black Shoe"],
        "category": ["Shirts", "Shirts", "Shirts", "Jeans", "Jeans", "Casual Shoes"],
        "sub_category": ["Topwear", "Topwear", "Topwear", "Bottomwear", "Bottomwear", "Shoes"],
        "master_category": ["Apparel"] * 5 + ["Footwear"],
        "gender": ["Men", "Men", "Women", "Men", "Women", "Unisex"],
        "primary_color": ["Blue", "Blue", "Red", "Blue", "Blue", "Black"],
        "price": [999, 1299, 799, 1499, 1999, 2499],
    })
    base = {"Shirts": rng.normal(size=8), "Jeans": rng.normal(size=8), "Casual Shoes": rng.normal(size=8)}
    clip = np.stack([base[c] + 0.1 * rng.normal(size=8) for c in meta.category]).astype(np.float32)
    clip /= np.linalg.norm(clip, axis=1, keepdims=True)
    col = {"Blue": [1, 0, 0], "Red": [0, 1, 0], "Black": [0, 0, 1]}
    color = np.array([col[c] for c in meta.primary_color], dtype=np.float16)
    pattern = np.ones((6, 2), dtype=np.float16) / np.sqrt(2)
    codes, vocab = {}, {}
    for level in TYPE_LEVELS:
        c, u = pd.factorize(meta[level])
        codes[level], vocab[level] = c.astype(np.int32), list(u)
    cat = Catalog(clip, color, pattern, np.arange(1, 7, dtype=np.int64), meta, codes, vocab,
                  build_faiss_index(clip), {})
    return HybridSearcher(cat, embedder=None)
