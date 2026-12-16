"""Two-stage hybrid retrieval engine shared by the API, CLI and offline evaluation.

Stage 1 — recall:  FAISS inner-product search over CLIP vectors -> top `pool` candidates.
Stage 2 — rerank:  on those candidates only, compute
      score = w_clip*cos(CLIP) + w_color*cos(colour hist) + w_pattern*cos(texture) + w_type*type_sim
  and optionally drop candidates of a different garment sub-category (hard filter).

Why two stages: CLIP is the strongest single signal and FAISS makes it cheap; the colour /
texture descriptors are 1,800+ dims and only need to be compared for plausible candidates.
`pool=None` disables stage 1 (full scan) — used by the evaluation to measure what the
candidate cut-off costs.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import faiss
import numpy as np
import pandas as pd
from PIL import Image

from .color_pattern_embedder import embed_pil
from .config import Settings, Weights, settings as default_settings
from .garment_type import TypeGuess, infer_type, type_mask, type_similarity

TYPE_LEVELS = ("category", "sub_category", "master_category")
INFER_K = 10  # neighbours used to infer the query's garment type


@dataclass
class Catalog:
    clip: np.ndarray  # (N, D) float32
    color: np.ndarray | None  # (N, 1808) float16
    pattern: np.ndarray | None  # (N, 38) float16
    p_ids: np.ndarray  # (N,) int64
    meta: pd.DataFrame
    codes: dict[str, np.ndarray]
    vocab: dict[str, list[str]]
    index: faiss.Index
    info: dict

    @classmethod
    def load(cls, artifacts: Path) -> "Catalog":
        need = ["clip_embeddings.npy", "p_ids.npy", "metadata.csv"]
        for f in need:
            if not (artifacts / f).is_file():
                raise FileNotFoundError(f"{artifacts / f} missing — run: python build_index.py")
        clip = np.load(artifacts / "clip_embeddings.npy")
        color = np.load(artifacts / "color_embeddings.npy") if (artifacts / "color_embeddings.npy").is_file() else None
        pattern = (
            np.load(artifacts / "pattern_embeddings.npy") if (artifacts / "pattern_embeddings.npy").is_file() else None
        )
        p_ids = np.load(artifacts / "p_ids.npy")
        meta = pd.read_csv(artifacts / "metadata.csv", dtype={"product_id": str}, keep_default_na=False)
        codes, vocab = {}, {}
        for level in TYPE_LEVELS:
            c, uniques = pd.factorize(meta[level])
            codes[level], vocab[level] = c.astype(np.int32), list(uniques)
        idx_path = artifacts / "faiss.index"
        if idx_path.is_file():
            index = faiss.read_index(str(idx_path))
        else:
            from .index import build_faiss_index

            index = build_faiss_index(clip)
        info = json.loads((artifacts / "index_info.json").read_text()) if (artifacts / "index_info.json").is_file() else {}
        return cls(clip, color, pattern, p_ids, meta, codes, vocab, index, info)

    def __len__(self) -> int:
        return len(self.p_ids)


@dataclass
class QueryVectors:
    clip: np.ndarray
    color: np.ndarray | None = None
    pattern: np.ndarray | None = None


@dataclass
class SearchResult:
    results: list[dict]
    inferred_type: dict | None
    timings_ms: dict


class HybridSearcher:
    def __init__(self, catalog: Catalog, embedder=None, cfg: Settings = default_settings):
        self.cat = catalog
        self.embedder = embedder  # None in offline evaluation (vectors come from artifacts)
        self.cfg = cfg
        self._pid_to_row = {int(p): i for i, p in enumerate(catalog.p_ids)}
        self._gender = catalog.meta["gender"].to_numpy()
        self._colour = catalog.meta["primary_color"].str.lower().to_numpy()
        self._price = pd.to_numeric(catalog.meta.get("price", pd.Series(np.nan, index=catalog.meta.index)),
                                    errors="coerce").to_numpy()

    # ------------------------------------------------------------------ helpers
    @classmethod
    def from_settings(cls, cfg: Settings = default_settings, load_model: bool = True) -> "HybridSearcher":
        catalog = Catalog.load(cfg.artifacts_dir)
        embedder = None
        if load_model:
            from .clip_embedder import CLIPEmbedder

            embedder = CLIPEmbedder(catalog.info.get("model", cfg.model_name), catalog.info.get("pretrained", cfg.pretrained))
        return cls(catalog, embedder, cfg)

    @staticmethod
    def _rows(mat: np.ndarray, idx: np.ndarray) -> np.ndarray:
        """Candidate rows as float32 (descriptors are stored fp16 to halve RAM)."""
        return np.asarray(mat[idx], dtype=np.float32)

    def row_of(self, pid: int | str) -> int | None:
        return self._pid_to_row.get(int(pid))

    def stored_vectors(self, row: int) -> QueryVectors:
        c = self.cat
        return QueryVectors(
            c.clip[row],
            None if c.color is None else c.color[row].astype(np.float32),
            None if c.pattern is None else c.pattern[row].astype(np.float32),
        )

    def encode_image(self, img: Image.Image) -> QueryVectors:
        img = img.convert("RGB")
        qc, qp = embed_pil(img)
        return QueryVectors(self.embedder.embed_pil(img), qc, qp)

    def filter_mask(self, filters: dict | None) -> np.ndarray | None:
        """Metadata filters (gender / colour / category / price) -> boolean mask over catalog."""
        if not filters:
            return None
        m = np.ones(len(self.cat), dtype=bool)
        if g := filters.get("gender"):
            allowed = {"men": ["Men", "Unisex"], "women": ["Women", "Unisex"],
                       "boys": ["Boys"], "girls": ["Girls"], "kids": ["Boys", "Girls"],
                       "unisex": ["Unisex"]}.get(g.lower(), [g])
            m &= np.isin(self._gender, allowed)
        if col := filters.get("color"):
            m &= self._colour == col.lower()
        for level in ("category", "sub_category", "master_category"):
            if v := filters.get(level):
                vals = [v] if isinstance(v, str) else list(v)
                m &= np.isin(self.cat.meta[level].str.lower().to_numpy(), [x.lower() for x in vals])
        if (mx := filters.get("max_price")) is not None:
            m &= self._price <= float(mx)
        if (mn := filters.get("min_price")) is not None:
            m &= self._price >= float(mn)
        return m

    def _candidates(self, q: np.ndarray, pool: int | None, mask: np.ndarray | None) -> tuple[np.ndarray, np.ndarray]:
        """Stage 1. Returns (indices, clip_sims), sorted by CLIP similarity."""
        n = len(self.cat)
        if pool is None or pool >= n or mask is not None:
            # Full scan: also used when metadata filters are on, so selective filters can't
            # starve the result list (44k x 512 matmul is ~ms).
            idx = np.arange(n) if mask is None else np.flatnonzero(mask)
            sims = self.cat.clip[idx] @ q
            order = np.argsort(-sims)
            if pool is not None:
                order = order[:pool]
            return idx[order], sims[order]
        sims, idx = self.cat.index.search(q[None, :].astype(np.float32), pool)
        keep = idx[0] >= 0
        return idx[0][keep], sims[0][keep]

    # ------------------------------------------------------------------ core
    def search_vectors(
        self,
        q: QueryVectors,
        k: int = 10,
        *,
        exclude_rows: Iterable[int] = (),
        known_type_row: int | None = None,
        weights: Weights | None = None,
        pool: int | None | str = "default",
        use_type: bool = True,
        hard_filter: bool | None = None,
        filters: dict | None = None,
    ) -> SearchResult:
        w = weights or self.cfg.weights
        hard_filter = self.cfg.hard_filter if hard_filter is None else hard_filter
        pool = self.cfg.candidate_pool if pool == "default" else pool
        t0 = time.perf_counter()
        idx, clip_s = self._candidates(q.clip, pool, self.filter_mask(filters))
        excl = set(int(r) for r in exclude_rows)
        if excl:
            keep = ~np.isin(idx, list(excl))
            idx, clip_s = idx[keep], clip_s[keep]
        t1 = time.perf_counter()

        guess: TypeGuess | None = None
        if use_type and (w.type > 0 or hard_filter):
            if known_type_row is not None:
                c = self.cat.codes
                guess = TypeGuess(int(c["category"][known_type_row]), int(c["sub_category"][known_type_row]),
                                  int(c["master_category"][known_type_row]), 1.0)
            else:
                guess = infer_type(clip_s[:INFER_K], idx[:INFER_K], self.cat.codes)

        score = w.clip * clip_s
        color_s = pattern_s = type_s = None
        if w.color and q.color is not None and self.cat.color is not None:
            color_s = self._rows(self.cat.color, idx) @ q.color
            score = score + w.color * color_s
        if w.pattern and q.pattern is not None and self.cat.pattern is not None:
            pattern_s = self._rows(self.cat.pattern, idx) @ q.pattern
            score = score + w.pattern * pattern_s
        if guess is not None and w.type:
            type_s = type_similarity(guess, self.cat.codes, idx)
            score = score + w.type * type_s
        if guess is not None and hard_filter:
            score = np.where(type_mask(guess, self.cat.codes, idx), score, -np.inf)

        top = np.argsort(-score)[:k]
        top = top[np.isfinite(score[top])]
        t2 = time.perf_counter()

        def comp(arr, i):
            return None if arr is None else round(float(arr[i]), 4)

        results = [
            {
                "p_id": int(self.cat.p_ids[idx[i]]),
                "score": round(float(score[i]), 4),
                "components": {"clip": comp(clip_s, i), "color": comp(color_s, i),
                               "pattern": comp(pattern_s, i), "type": comp(type_s, i)},
            }
            for i in top
        ]
        return SearchResult(
            results,
            guess.as_dict(self.cat.vocab) if guess else None,
            {"recall_ms": round((t1 - t0) * 1e3, 2), "rerank_ms": round((t2 - t1) * 1e3, 2)},
        )

    # ------------------------------------------------------------------ public API
    def search_image(self, img: Image.Image, k: int = 10, filters: dict | None = None) -> SearchResult:
        t = time.perf_counter()
        q = self.encode_image(img)
        embed_ms = round((time.perf_counter() - t) * 1e3, 2)
        res = self.search_vectors(q, k, filters=filters)
        res.timings_ms = {"embed_ms": embed_ms, **res.timings_ms}
        return res

    def similar(self, pid: int | str, k: int = 12) -> SearchResult:
        row = self.row_of(pid)
        if row is None:
            raise KeyError(pid)
        return self.search_vectors(self.stored_vectors(row), k, exclude_rows=[row], known_type_row=row)

    def search_text(self, text: str, k: int = 20, filters: dict | None = None) -> SearchResult:
        """Text -> image retrieval through CLIP's shared embedding space (no colour/texture)."""
        t = time.perf_counter()
        prompt = text if len(text.split()) > 3 else f"a product photo of {text}"
        q = QueryVectors(self.embedder.embed_text([prompt])[0])
        embed_ms = round((time.perf_counter() - t) * 1e3, 2)
        res = self.search_vectors(q, k, weights=Weights(1.0, 0, 0, 0), use_type=False, hard_filter=False,
                                  filters=filters)
        res.timings_ms = {"embed_ms": embed_ms, **res.timings_ms}
        return res

    def product(self, pid: int | str) -> dict | None:
        row = self.row_of(pid)
        return None if row is None else self.cat.meta.iloc[row].to_dict()
