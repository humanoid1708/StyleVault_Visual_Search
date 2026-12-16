"""
StyleVault ML inference service (FastAPI).

The CLIP model, embedding matrices and FAISS index are loaded ONCE at startup and kept in
memory. The previous design spawned `python query_similar.py` per request, which re-imported
torch and reloaded CLIP every time (~9.5 s median per search).

Run:  uvicorn app.main:app --port 8000
Docs: http://localhost:8000/docs
"""

from __future__ import annotations

import io
import logging
import time
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

from src.config import settings
from src.retrieval import HybridSearcher, SearchResult

log = logging.getLogger("ml-service")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

STATE: dict = {}
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    t = time.perf_counter()
    searcher = HybridSearcher.from_settings(settings)
    # warm-up: first CUDA call pays kernel/cuDNN init cost; do it before serving traffic
    searcher.search_text("warm up", k=1)
    STATE["searcher"] = searcher
    STATE["loaded_s"] = round(time.perf_counter() - t, 2)
    log.info("loaded %s items, model=%s on %s in %ss", len(searcher.cat),
             searcher.embedder.model_name, searcher.embedder.device, STATE["loaded_s"])
    from .assistant import ShoppingAssistant

    STATE["assistant"] = ShoppingAssistant(searcher)
    yield
    STATE.clear()


app = FastAPI(title="StyleVault ML service", version="2.0.0", lifespan=lifespan)


def searcher() -> HybridSearcher:
    s = STATE.get("searcher")
    if s is None:
        raise HTTPException(503, "model not loaded")
    return s


def payload(res: SearchResult, started: float) -> dict:
    return {
        "results": res.results,
        "inferred_type": res.inferred_type,
        "timings_ms": {**res.timings_ms, "total_ms": round((time.perf_counter() - started) * 1e3, 2)},
    }


# Endpoints are plain `def`: FastAPI runs them in its threadpool, so CPU/GPU-bound inference
# never blocks the event loop.
@app.get("/health")
def health():
    s = STATE.get("searcher")
    if not s:
        return {"status": "loading"}
    return {
        "status": "ok",
        "items": len(s.cat),
        "model": s.embedder.model_name,
        "device": str(s.embedder.device),
        "faiss_index": settings.faiss_index,
        "candidate_pool": settings.candidate_pool,
        "startup_s": STATE.get("loaded_s"),
        "assistant_llm": STATE["assistant"].llm_enabled if "assistant" in STATE else None,
    }


@app.post("/search/image")
def search_image(
    image: UploadFile = File(...),
    top_k: int = Form(10, ge=1, le=50),
    gender: Optional[str] = Form(None),
):
    t = time.perf_counter()
    if image.content_type not in ALLOWED_TYPES:
        raise HTTPException(415, f"unsupported type {image.content_type}; use JPEG, PNG or WebP")
    data = image.file.read(int(settings.max_upload_mb * 1024 * 1024) + 1)
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"image larger than {settings.max_upload_mb} MB")
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError):
        raise HTTPException(400, "file is not a decodable image")
    res = searcher().search_image(img, top_k, filters={"gender": gender} if gender else None)
    return payload(res, t)


class TextQuery(BaseModel):
    query: str = Field(..., min_length=1, max_length=200)
    top_k: int = Field(20, ge=1, le=100)
    gender: Optional[str] = None
    color: Optional[str] = None
    category: Optional[str] = None
    max_price: Optional[float] = None


@app.post("/search/text")
def search_text(q: TextQuery):
    t = time.perf_counter()
    filters = {k: v for k, v in q.model_dump(exclude={"query", "top_k"}).items() if v is not None}
    return payload(searcher().search_text(q.query, q.top_k, filters or None), t)


@app.get("/similar/{pid}")
def similar(pid: int, top_k: int = Query(12, ge=1, le=50)):
    t = time.perf_counter()
    try:
        return payload(searcher().similar(pid, top_k), t)
    except KeyError:
        raise HTTPException(404, f"product {pid} not in index")


class ChatTurn(BaseModel):
    role: str = Field(..., pattern="^(user|assistant)$")
    content: str = Field(..., max_length=2000)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=500)
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)


@app.post("/assistant/chat")
def assistant_chat(req: ChatRequest):
    t = time.perf_counter()
    out = STATE["assistant"].chat(req.message, [h.model_dump() for h in req.history])
    out["timings_ms"] = {"total_ms": round((time.perf_counter() - t) * 1e3, 2)}
    return out
