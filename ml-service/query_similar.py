"""
CLI for the hybrid search engine (handy for debugging without the API).

  python query_similar.py --query path/to/photo.jpg --topk 10
  python query_similar.py --text "red floral kurta for women"
  python query_similar.py --similar 15970
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image

from src.retrieval import HybridSearcher


def main() -> None:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--query", type=Path, help="image file")
    g.add_argument("--text", help="natural-language query")
    g.add_argument("--similar", help="catalog product id")
    ap.add_argument("--topk", type=int, default=10)
    args = ap.parse_args()

    s = HybridSearcher.from_settings()
    if args.query:
        res = s.search_image(Image.open(args.query), args.topk)
    elif args.text:
        res = s.search_text(args.text, args.topk)
    else:
        res = s.similar(args.similar, args.topk)

    print(f"inferred type: {json.dumps(res.inferred_type)}   timings: {res.timings_ms}")
    for rank, r in enumerate(res.results, 1):
        p = s.product(r["p_id"]) or {}
        print(f"{rank:>2}. p_id={r['p_id']:<6} score={r['score']:.4f}  {p.get('product_name', '')[:60]}"
              f"  [{p.get('category', '')}/{p.get('primary_color', '')}]  {r['components']}")


if __name__ == "__main__":
    main()
