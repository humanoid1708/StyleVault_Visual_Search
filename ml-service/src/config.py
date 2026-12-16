"""Central configuration (env-overridable) so no path is hardcoded anywhere."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = SERVICE_DIR.parent


def _path(env: str, default: Path) -> Path:
    return Path(os.environ.get(env, default)).resolve()


@dataclass(frozen=True)
class Weights:
    """Hybrid score = clip*CLIP + color*colour-hist + pattern*texture + type*garment-type.

    Defaults were grid-searched on a 1,000-query validation split (evaluate.py) and confirmed
    on a separate 1,000-query test split. The original hand-picked weights were
    0.44 / 0.28 / 0.16 / 0.12 (see docs/benchmarks/eval_results.md for the comparison).
    """

    clip: float = 0.3
    color: float = 0.1
    pattern: float = 0.0  # texture adds nothing at 60x80 px; descriptor kept for higher-res catalogs
    type: float = 0.6

    def as_tuple(self) -> tuple[float, float, float, float]:
        return (self.clip, self.color, self.pattern, self.type)


@dataclass(frozen=True)
class Settings:
    artifacts_dir: Path = field(default_factory=lambda: _path("ARTIFACTS_DIR", SERVICE_DIR / "artifacts"))
    catalog_csv: Path = field(
        default_factory=lambda: _path("CATALOG_CSV", REPO_DIR / "data-pipeline" / "products_clean.csv")
    )
    images_dir: Path = field(default_factory=lambda: _path("IMAGES_DIR", REPO_DIR / "data-pipeline" / "raw" / "images"))
    model_name: str = os.environ.get("CLIP_MODEL", "ViT-B-32")
    pretrained: str = os.environ.get("CLIP_PRETRAINED", "laion2b_s34b_b79k")
    # Stage-1 FAISS candidate pool re-ranked by the hybrid scorer
    candidate_pool: int = int(os.environ.get("CANDIDATE_POOL", "1000"))
    faiss_index: str = os.environ.get("FAISS_INDEX", "flat")  # flat | hnsw
    # Hard garment-type filter; tuning found the soft type score alone works better
    hard_filter: bool = os.environ.get("HARD_TYPE_FILTER", "0") == "1"
    max_upload_mb: float = float(os.environ.get("MAX_UPLOAD_MB", "5"))
    weights: Weights = field(default_factory=Weights)


settings = Settings()
