"""
StyleVault catalog ETL — one command from raw Kaggle dump to a validated, searchable catalog.

    python etl.py                       # extract -> transform -> validate -> write CSV
    python etl.py --seed --index        # ...then load MongoDB and build the ML index
    python etl.py --max-products 5000   # stratified subset (fast local dev)

Source: Kaggle "Fashion Product Images (Small)" (paramaggarwal/fashion-product-images-small)
        -> data-pipeline/raw/styles.csv + data-pipeline/raw/images/<id>.jpg

Steps
  1. extract   : robust CSV read. productDisplayName contains *unquoted* commas in 22 rows,
                 which pandas' on_bad_lines='skip' silently drops; we split on the first 9
                 commas only, so every row is recovered.
  2. transform : rename to the app schema, keep the dataset's real gender/colour/category
                 labels, derive brand (first token of the display name — the dataset has no
                 brand column), generate a text description, attach image paths.
                 The dataset has NO prices: we generate deterministic synthetic prices
                 (category price band + hash jitter) so filters/sorting are stable across runs.
  3. validate  : schema + integrity checks (unique ids, non-empty names, image exists and is
                 non-trivial, price <= mrp). Rejected rows are counted by reason.
  4. load      : write products_clean.csv + etl_report.json; optional MongoDB seed
                 (tatacliq-backend `npm run seed`) and ML index build (ml-service/build_index.py).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
from PIL import Image

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent

RAW_CSV = ROOT / "raw" / "styles.csv"
RAW_IMAGES = ROOT / "raw" / "images"
OUT_CSV = ROOT / "products_clean.csv"
REPORT = ROOT / "etl_report.json"

EXPECTED_COLS = [
    "id", "gender", "masterCategory", "subCategory", "articleType",
    "baseColour", "season", "year", "usage", "productDisplayName",
]

# Price bands (INR) per masterCategory, with article-level overrides. Synthetic but plausible.
PRICE_BANDS = {
    "Apparel": (399, 2499),
    "Footwear": (799, 4999),
    "Accessories": (299, 2999),
    "Personal Care": (149, 1499),
    "Free Items": (99, 499),
    "Sporting Goods": (499, 2999),
    "Home": (299, 1499),
}
ARTICLE_BANDS = {
    "Watches": (1499, 9999),
    "Handbags": (999, 4999),
    "Sarees": (999, 5999),
    "Jackets": (1499, 5999),
    "Blazers": (1999, 6999),
    "Suits": (2999, 9999),
    "Sunglasses": (799, 3999),
    "Socks": (149, 499),
    "Innerwear Vests": (199, 699),
    "Briefs": (199, 699),
}
DISCOUNTS = [0, 10, 15, 20, 25, 30, 40, 50, 60]

log = logging.getLogger("etl")


# --------------------------------------------------------------------------- extract
def extract(csv_path: Path) -> tuple[pd.DataFrame, dict]:
    rows, recovered, bad = [], 0, 0
    with open(csv_path, encoding="utf-8", errors="replace") as f:
        header = f.readline().strip().split(",")
        if header != EXPECTED_COLS:
            raise SystemExit(f"Unexpected header: {header}")
        for line in f:
            line = line.rstrip("\n\r")
            if not line:
                continue
            parts = line.split(",", len(EXPECTED_COLS) - 1)  # name keeps its commas
            if len(parts) != len(EXPECTED_COLS):
                bad += 1
                continue
            if line.count(",") > len(EXPECTED_COLS) - 1:
                recovered += 1
            rows.append(parts)
    df = pd.DataFrame(rows, columns=EXPECTED_COLS)
    stats = {"raw_rows": len(df) + bad, "unparseable": bad, "recovered_comma_rows": recovered}
    log.info("extract: %s rows (%s recovered with commas in name, %s unparseable)", len(df), recovered, bad)
    return df, stats


# --------------------------------------------------------------------------- transform
def _h(pid: str, salt: str) -> int:
    return int(hashlib.md5(f"{salt}:{pid}".encode()).hexdigest()[:8], 16)


def synthetic_price(pid: str, master: str, article: str) -> tuple[int, int]:
    lo, hi = ARTICLE_BANDS.get(article) or PRICE_BANDS.get(master, (399, 1999))
    mrp = lo + _h(pid, "mrp") % (hi - lo + 1)
    mrp = int(round(mrp / 50.0) * 50) - 1  # 1499-style price points
    disc = DISCOUNTS[_h(pid, "disc") % len(DISCOUNTS)]
    price = max(99, int(round(mrp * (1 - disc / 100) / 10.0) * 10) - 1)
    return price, max(mrp, price)


def describe(r: pd.Series) -> str:
    who = {"Men": "men", "Women": "women", "Boys": "boys", "Girls": "girls"}.get(r.gender, "everyone")
    colour, article = r.primary_color, r.category.lower()
    bits = [f"{colour} {article} for {who}" if colour else f"{article} for {who}"]
    if r.usage:
        bits.append(f"{r.usage.lower()} wear")
    if r.season:
        yr = "" if pd.isna(r.year) else f" {r.year}"
        bits.append(f"{r.season.lower()}{yr} collection")
    return (", ".join(bits) + ".").capitalize()


def transform(df: pd.DataFrame, images_dir: Path) -> pd.DataFrame:
    df = df.apply(lambda c: c.str.strip())
    df = df.rename(columns={
        "id": "product_id",
        "productDisplayName": "product_name",
        "articleType": "category",
        "subCategory": "sub_category",
        "masterCategory": "master_category",
        "baseColour": "primary_color",
    })
    df["brand"] = df["product_name"].str.split().str[0].fillna("Unknown")
    prices = [synthetic_price(p, m, a) for p, m, a in zip(df.product_id, df.master_category, df.category)]
    df["price"] = [p for p, _ in prices]
    df["mrp"] = [m for _, m in prices]
    df["year"] = pd.to_numeric(df["year"], errors="coerce").astype("Int64")
    df["description"] = df.apply(describe, axis=1)
    df["image_file"] = df["product_id"] + ".jpg"
    df["image_path"] = df["image_file"].map(lambda f: str(images_dir / f))
    return df


# --------------------------------------------------------------------------- validate
def _decodable(path: str) -> bool:
    """True if the file exists and decodes as an image (catches truncated/corrupt JPEGs)."""
    try:
        with Image.open(path) as im:
            im.load()
            return im.width >= 32 and im.height >= 32
    except (OSError, ValueError):
        return False


def validate(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    reasons: dict[str, int] = {}

    def drop(mask: pd.Series, why: str) -> None:
        n = int(mask.sum())
        if n:
            reasons[why] = reasons.get(why, 0) + n
        nonlocal df
        df = df[~mask.reindex(df.index, fill_value=False)]

    drop(~df.product_id.str.fullmatch(r"\d+"), "non_numeric_id")
    drop(df.product_name.isna() | (df.product_name.str.len() == 0), "empty_name")
    drop(df.category.isna() | (df.category == ""), "empty_category")
    dup = df.duplicated("product_id", keep="first")
    drop(dup, "duplicate_id")
    exists = df.image_path.map(lambda p: Path(p).is_file())
    drop(~exists, "missing_image")
    with ThreadPoolExecutor(max_workers=16) as ex:
        ok = pd.Series(list(ex.map(_decodable, df.image_path)), index=df.index)
    drop(~ok, "corrupt_image")
    drop(df.price > df.mrp, "price_gt_mrp")

    assert df.product_id.is_unique
    log.info("validate: kept %s rows, rejected %s", len(df), reasons or "none")
    return df, reasons


# --------------------------------------------------------------------------- sample
def stratified_sample(df: pd.DataFrame, n: int, seed: int = 42) -> pd.DataFrame:
    if n <= 0 or n >= len(df):
        return df
    frac = n / len(df)
    parts = [g.sample(max(1, round(len(g) * frac)), random_state=seed) for _, g in df.groupby("category")]
    return pd.concat(parts).sample(frac=1, random_state=seed).head(n)


# --------------------------------------------------------------------------- load
FINAL_COLS = [
    "product_id", "product_name", "brand", "gender", "master_category", "sub_category",
    "category", "primary_color", "usage", "season", "year", "price", "mrp",
    "description", "image_file",
]


def run(cmd: list[str], cwd: Path) -> None:
    log.info("$ %s  (cwd=%s)", " ".join(cmd), cwd)
    subprocess.run(cmd, cwd=cwd, check=True, shell=sys.platform == "win32" and cmd[0] == "npm")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw-csv", type=Path, default=RAW_CSV)
    ap.add_argument("--images-dir", type=Path, default=RAW_IMAGES)
    ap.add_argument("--out", type=Path, default=OUT_CSV)
    ap.add_argument("--max-products", type=int, default=0, help="0 = full catalog")
    ap.add_argument("--seed", action="store_true", help="load MongoDB via tatacliq-backend `npm run seed`")
    ap.add_argument("--index", action="store_true", help="build ML index via ml-service/build_index.py")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    t0 = time.perf_counter()
    raw, ext_stats = extract(args.raw_csv)
    df = transform(raw, args.images_dir.resolve())
    df, rejected = validate(df)
    df = stratified_sample(df, args.max_products)
    df[FINAL_COLS].to_csv(args.out, index=False)

    report = {
        **ext_stats,
        "rejected": rejected,
        "output_rows": len(df),
        "categories": int(df.category.nunique()),
        "by_master_category": df.master_category.value_counts().to_dict(),
        "by_gender": df.gender.value_counts().to_dict(),
        "seconds": round(time.perf_counter() - t0, 2),
        "output": str(args.out),
    }
    REPORT.write_text(json.dumps(report, indent=2))
    log.info("wrote %s rows -> %s (%.1fs)", len(df), args.out, report["seconds"])

    if args.seed:
        run(["npm", "run", "seed"], REPO / "tatacliq-backend")
    if args.index:
        run([sys.executable, "build_index.py", "--catalog", str(args.out),
             "--images-dir", str(args.images_dir)], REPO / "ml-service")


if __name__ == "__main__":
    main()
