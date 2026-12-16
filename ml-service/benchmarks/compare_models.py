"""
Compare vision-language backbones for this catalog (CLIP-only retrieval, no colour/texture).

    python benchmarks/compare_models.py          # -> docs/benchmarks/model_comparison.{json,md}

Subset: 6,000 products, stratified by article type (seed 0) so every model sees the same data.
  * image->image : 1,000 query items, self excluded, same metrics as evaluate.py
  * text->image  : one templated query per distinct (colour, article type, gender) among
                   sampled items, e.g. "navy blue shirts for men"; graded the same way.
  * throughput   : images/second for embedding on this machine's GPU.
"""

from __future__ import annotations

import gc
import json
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_index import clip_all  # noqa: E402
from src.config import settings  # noqa: E402
from src.metrics import score_ranking, summarize  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "benchmarks"
MODELS = [
    ("ViT-B-32", "laion2b_s34b_b79k"),          # current default (OpenCLIP, LAION-2B)
    ("ViT-B-16-SigLIP", "webli"),               # Google SigLIP (sigmoid loss), WebLI
    ("hf-hub:Marqo/marqo-fashionSigLIP", None), # SigLIP fine-tuned on fashion products
]


def main() -> None:
    meta = pd.read_csv(settings.artifacts_dir / "metadata.csv", dtype={"product_id": str}, keep_default_na=False)
    sub = (meta.groupby("category", group_keys=False)
               .apply(lambda g: g.sample(max(1, round(len(g) * 6000 / len(meta))), random_state=0))
               .reset_index(drop=True))
    sub = sub[sub.groupby("category")["category"].transform("size") >= 2].reset_index(drop=True)
    paths = [str(settings.images_dir / f"{p}.jpg") for p in sub.product_id]
    category = pd.factorize(sub.category)[0]
    colour = sub.primary_color.str.lower().to_numpy()
    cat_counts = np.bincount(category)
    cc = Counter(zip(category.tolist(), colour.tolist()))

    rng = np.random.default_rng(0)
    img_q = rng.choice(len(sub), size=1000, replace=False)
    seen, text_q = set(), []
    for r in rng.permutation(len(sub)):
        key = (colour[r], sub.category[r], sub.gender[r])
        if key not in seen and colour[r]:
            seen.add(key)
            g = {"Men": "men", "Women": "women", "Boys": "boys", "Girls": "girls"}.get(sub.gender[r], "everyone")
            text_q.append((r, f"{colour[r]} {sub.category[r].lower()} for {g}"))
        if len(text_q) == 400:
            break

    report = {"subset_items": len(sub), "image_queries": len(img_q), "text_queries": len(text_q), "models": {}}
    for name, pretrained in MODELS:
        print(f"=== {name}")
        from src.clip_embedder import CLIPEmbedder

        embedder = CLIPEmbedder(name, pretrained)          # load outside the timed region
        clip_all(paths[:256], name, pretrained, batch=128, emb=embedder)  # warm-up (CUDA init)
        t = time.perf_counter()
        emb, _ = clip_all(paths, name, pretrained, batch=128, emb=embedder)
        secs = time.perf_counter() - t
        E = torch.from_numpy(emb).cuda() if torch.cuda.is_available() else torch.from_numpy(emb)

        sims = (E[torch.from_numpy(img_q).to(E.device)] @ E.T).float()
        sims[torch.arange(len(img_q)), torch.from_numpy(img_q).to(E.device)] = -1e4
        top = torch.topk(sims, 10, dim=1).indices.cpu().numpy()
        img_scores = summarize([score_ranking(top[i], q, category, colour, cat_counts, cc)
                                for i, q in enumerate(img_q)])

        T = torch.from_numpy(embedder.embed_text([q for _, q in text_q])).to(E.device)
        ttop = torch.topk((T @ E.T).float(), 10, dim=1).indices.cpu().numpy()
        txt_scores = summarize([score_ranking(ttop[i], r, category, colour, cat_counts, cc, query_in_catalog=False)
                                for i, (r, _) in enumerate(text_q)])

        report["models"][f"{name}{'/' + pretrained if pretrained else ''}"] = {
            "dim": int(emb.shape[1]),
            "embed_images_per_s": round(len(paths) / secs, 1),
            "image_to_image": img_scores,
            "text_to_image": txt_scores,
        }
        print(json.dumps(report["models"], indent=1)[-600:])
        del embedder, E, sims, T
        gc.collect()
        torch.cuda.empty_cache()

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "model_comparison.json").write_text(json.dumps(report, indent=2))
    lines = ["| Model | dim | img/s (encode, RTX 4050) | img->img P@10 type | img->img nDCG@10 | text->img P@10 type | text->img P@10 type+colour | text->img nDCG@10 |",
             "|---|---|---|---|---|---|---|---|"]
    for m, r in report["models"].items():
        i, tx = r["image_to_image"], r["text_to_image"]
        lines.append(f"| {m} | {r['dim']} | {r['embed_images_per_s']} | {i['P@10_type']:.3f} | {i['nDCG@10']:.3f} | "
                     f"{tx['P@10_type']:.3f} | {tx['P@10_type+colour']:.3f} | {tx['nDCG@10']:.3f} |")
    (OUT / "model_comparison.md").write_text(
        f"Subset of {len(sub):,} items (stratified), {len(img_q)} image queries, {len(text_q)} text queries.\n\n"
        + "\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
