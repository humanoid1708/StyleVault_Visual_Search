"""
Latency / throughput benchmark against the running services.

    python benchmarks/latency.py --ml http://127.0.0.1:8000 --api http://127.0.0.1:5000

Measures (sequential unless noted), using random catalog images as uploads:
  ml  /search/image, /similar/{id}, /search/text
  api /api/products/search-by-image  (end-to-end: Node upload validation + sharp + ML + Mongo)
  api /api/products/{id}/similar     (cold = ML call, warm = LRU cache hit)
  ml  /search/image with N concurrent clients -> throughput
Compares against docs/benchmarks/baseline_latency.json (old spawn-per-request design).
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "benchmarks" / "latency_results.json"
TEXTS = ["red floral kurta", "black running shoes", "white formal shirt for men", "denim jacket",
         "gold analog watch for women", "blue jeans", "leather handbag", "printed maxi dress"]


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))], 1)


def stats(ms: list[float]) -> dict:
    return {"n": len(ms), "p50_ms": pct(ms, 50), "p95_ms": pct(ms, 95), "mean_ms": round(statistics.mean(ms), 1)}


def timed(fn) -> float:
    t = time.perf_counter()
    r = fn()
    r.raise_for_status()
    return (time.perf_counter() - t) * 1000


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ml", default="http://127.0.0.1:8000")
    ap.add_argument("--api", default="http://127.0.0.1:5000")
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--images-dir", type=Path, default=ROOT / "data-pipeline" / "raw" / "images")
    args = ap.parse_args()

    random.seed(7)
    files = random.sample(sorted(args.images_dir.glob("*.jpg")), args.n * 3)
    ids = [f.stem for f in files]
    c = httpx.Client(timeout=60)
    def up(base: str, path: str, f: Path):
        return c.post(f"{base}{path}", files={"image": (f.name, f.read_bytes(), "image/jpeg")})

    for f in files[:5]:  # warm-up
        up(args.ml, "/search/image", f)

    res = {}
    res["ml_search_image"] = stats([timed(lambda f=f: up(args.ml, "/search/image", f)) for f in files[: args.n]])
    res["ml_similar"] = stats([timed(lambda i=i: c.get(f"{args.ml}/similar/{i}")) for i in ids[: args.n]])
    res["ml_search_text"] = stats([timed(lambda t=t: c.post(f"{args.ml}/search/text", json={"query": t}))
                                   for t in (TEXTS * 10)[: args.n]])
    try:
        res["api_search_by_image_e2e"] = stats(
            [timed(lambda f=f: up(args.api, "/api/products/search-by-image", f)) for f in files[args.n: 2 * args.n]])
        cold_ids = ids[2 * args.n: 3 * args.n]
        res["api_similar_cold"] = stats([timed(lambda i=i: c.get(f"{args.api}/api/products/{i}/similar")) for i in cold_ids])
        res["api_similar_warm_cache"] = stats([timed(lambda i=i: c.get(f"{args.api}/api/products/{i}/similar")) for i in cold_ids])
    except httpx.HTTPError as e:
        print("API not reachable, skipping end-to-end:", e)

    # throughput with concurrent clients
    batch = files[: args.n * 2]
    t = time.perf_counter()
    with ThreadPoolExecutor(args.concurrency) as ex:
        lat = list(ex.map(lambda f: timed(lambda: up(args.ml, "/search/image", f)), batch))
    wall = time.perf_counter() - t
    res[f"ml_search_image_concurrency_{args.concurrency}"] = {**stats(lat), "throughput_rps": round(len(batch) / wall, 1)}

    base = json.loads((ROOT / "docs" / "benchmarks" / "baseline_latency.json").read_text())
    res["baseline_spawn_per_request_median_ms"] = base["median_s"] * 1000
    res["speedup_median_x"] = round(base["median_s"] * 1000 / res["ml_search_image"]["p50_ms"], 1)
    res["health"] = c.get(f"{args.ml}/health").json()
    res["measured_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    OUT.write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
