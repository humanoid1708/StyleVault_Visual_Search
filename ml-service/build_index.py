"""
Offline indexing: catalog CSV + images -> embedding artifacts + FAISS index.

    python build_index.py                               # full catalog, default CLIP
    python build_index.py --max-images 5000             # quick dev index
    python build_index.py --model ViT-B-16-SigLIP --pretrained webli --clip-only \
        --out-dir artifacts_siglip --ids-file artifacts/bench_ids.npy  # model benchmark

Outputs (in --out-dir):
  clip_embeddings.npy     (N, D)    float32, L2-normalised
  color_embeddings.npy    (N, 1808) float16, Lab a*b* + HS histograms (foreground only)
  pattern_embeddings.npy  (N, 38)   float16, LBP + Sobel-magnitude histograms
  p_ids.npy               (N,)      int64
  metadata.csv                      catalog rows aligned with the arrays
  faiss.index                       inner-product index over CLIP vectors
  index_info.json                   model, sizes, timings

Colour/texture descriptors are CPU-bound -> process pool across all cores.
CLIP is GPU-bound -> loader threads decode+preprocess while the GPU encodes in fp16.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image
from tqdm import tqdm

from src.config import settings

# NOTE: torch / faiss are imported lazily. On Windows, process-pool workers re-import this
# module (spawn start method); importing torch at top level made every worker load it and
# exhausted memory on a 16 GB laptop.


def load_catalog(csv: Path, images_dir: Path, max_images: int | None, ids_file: Path | None) -> pd.DataFrame:
    df = pd.read_csv(csv, dtype={"product_id": str})
    df["path"] = df["product_id"].map(lambda p: str(images_dir / f"{p}.jpg"))
    df = df[df["path"].map(os.path.isfile)]
    if ids_file is not None:
        keep = set(np.load(ids_file).astype(str))
        df = df[df["product_id"].isin(keep)]
    if max_images:
        df = df.sample(n=min(max_images, len(df)), random_state=42)
    return df.sort_values("product_id", key=lambda s: s.astype(int)).reset_index(drop=True)


def color_pattern_all(paths: list[str], workers: int) -> tuple[np.ndarray, np.ndarray]:
    from src.color_pattern_embedder import embed_path

    colors, patterns = [], []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for c, p in tqdm(ex.map(embed_path, paths, chunksize=64), total=len(paths), desc="colour+texture"):
            colors.append(c)
            patterns.append(p)
    return np.stack(colors).astype(np.float16), np.stack(patterns).astype(np.float16)


def clip_all(paths: list[str], model_name: str, pretrained: str, batch: int, emb=None) -> tuple[np.ndarray, object]:
    import torch

    from src.clip_embedder import CLIPEmbedder

    emb = emb or CLIPEmbedder(model_name, pretrained)

    def prep(p: str) -> "torch.Tensor":
        with Image.open(p) as im:
            return emb.preprocess(im.convert("RGB"))

    out = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for s in tqdm(range(0, len(paths), batch), desc=f"CLIP {model_name}"):
            tensors = list(pool.map(prep, paths[s : s + batch]))
            out.append(emb.embed_tensors(torch.stack(tensors)))
    return np.concatenate(out).astype(np.float32), emb


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", type=Path, default=settings.catalog_csv)
    ap.add_argument("--images-dir", type=Path, default=settings.images_dir)
    ap.add_argument("--out-dir", type=Path, default=settings.artifacts_dir)
    ap.add_argument("--model", default=settings.model_name)
    ap.add_argument("--pretrained", default=settings.pretrained)
    ap.add_argument("--max-images", type=int, default=None)
    ap.add_argument("--ids-file", type=Path, default=None, help=".npy of product ids to restrict to")
    ap.add_argument("--clip-batch", type=int, default=256)
    ap.add_argument("--workers", type=int, default=min(8, max(1, (os.cpu_count() or 2) - 2)))
    ap.add_argument("--clip-only", action="store_true", help="skip colour/texture (model benchmarks)")
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    df = load_catalog(args.catalog, args.images_dir, args.max_images, args.ids_file)
    if df.empty:
        raise SystemExit(f"No catalog images found under {args.images_dir}")
    paths = df["path"].tolist()
    print(f"Indexing {len(paths)} products from {args.catalog.name} -> {args.out_dir}")

    timings = {}
    if not args.clip_only:
        t = time.perf_counter()
        color, pattern = color_pattern_all(paths, args.workers)
        timings["color_pattern_s"] = round(time.perf_counter() - t, 1)
        np.save(args.out_dir / "color_embeddings.npy", color)
        np.save(args.out_dir / "pattern_embeddings.npy", pattern)

    t = time.perf_counter()
    clip, emb = clip_all(paths, args.model, args.pretrained, args.clip_batch)
    timings["clip_s"] = round(time.perf_counter() - t, 1)

    from src.index import build_faiss_index

    t = time.perf_counter()
    index = build_faiss_index(clip, kind=settings.faiss_index)
    timings["faiss_build_s"] = round(time.perf_counter() - t, 2)

    import faiss

    np.save(args.out_dir / "clip_embeddings.npy", clip)
    np.save(args.out_dir / "p_ids.npy", df["product_id"].astype(np.int64).to_numpy())
    faiss.write_index(index, str(args.out_dir / "faiss.index"))
    df.drop(columns=["path"]).to_csv(args.out_dir / "metadata.csv", index=False)

    info = {
        "items": len(df),
        "model": args.model,
        "pretrained": args.pretrained,
        "clip_dim": int(clip.shape[1]),
        "color_dim": None if args.clip_only else int(color.shape[1]),
        "pattern_dim": None if args.clip_only else int(pattern.shape[1]),
        "faiss_index": settings.faiss_index,
        "device": str(emb.device),
        "timings": timings,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    (args.out_dir / "index_info.json").write_text(json.dumps(info, indent=2))
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
