"""FAISS vector index over CLIP embeddings (stage 1 of retrieval)."""

from __future__ import annotations

import faiss
import numpy as np


def build_faiss_index(vectors: np.ndarray, kind: str = "flat") -> faiss.Index:
    """Inner product == cosine similarity because every vector is L2-normalised.

    flat : exact search, O(N·D) per query. At 44k x 512 this is a few ms on CPU — exact
           and simplest, so it is the default.
    hnsw : approximate graph index (M=32), sub-linear; worth it at millions of items.
    """
    vectors = np.ascontiguousarray(vectors, dtype=np.float32)
    d = vectors.shape[1]
    if kind == "hnsw":
        index = faiss.IndexHNSWFlat(d, 32, faiss.METRIC_INNER_PRODUCT)
        index.hnsw.efConstruction = 200
        index.hnsw.efSearch = 128
    elif kind == "flat":
        index = faiss.IndexFlatIP(d)
    else:
        raise ValueError(f"unknown FAISS index kind: {kind}")
    index.add(vectors)
    return index
