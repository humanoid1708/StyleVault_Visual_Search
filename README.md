# StyleVault — Multimodal Visual Search for Fashion E-Commerce

[![CI](https://github.com/humanoid1708/StyleVault_Visual_Search/actions/workflows/ci.yml/badge.svg)](https://github.com/humanoid1708/StyleVault_Visual_Search/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)
![Node.js](https://img.shields.io/badge/Node.js-20%2B-339933?logo=nodedotjs&logoColor=white)
![MongoDB](https://img.shields.io/badge/MongoDB-47A248?logo=mongodb&logoColor=white)

Upload a photo, describe an outfit in plain words, or chat with an AI stylist — StyleVault finds
matching products across a **44,441-item fashion catalog** in **~40 ms**.

![Visual search](docs/screenshots/visual_search.png)

| | |
|---|---|
| **Visual search** — photo → similar products, with the detected garment type and a per-signal score breakdown | **Hybrid text search** — MongoDB keyword + CLIP semantic retrieval fused with Reciprocal Rank Fusion |
| **AI stylist** — LangGraph workflow: intent → retrieval → "complete the look" → grounded reply (Claude, with a rule-based fallback) | **Similar items** on every product page, live from the ML service, LRU-cached |

## Results (measured, reproducible)

| What | Before | After |
|---|---|---|
| Catalog size | 1,989 products | **44,441 products** (142 article types) |
| Visual search latency (p50) | 9,470 ms (Python process + model reload per request) | **42 ms end-to-end** through the API, 37 ms at the ML service (**~228× faster**) |
| Throughput (8 concurrent clients, RTX 4050 laptop) | ~0.1 req/s (sequential) | **55 req/s** |
| "Similar items" quality — nDCG@10 (1,000 held-out queries) | 0.484 (original hand-set weights) | **0.604** (+25%); P@10 same-type **0.891** |
| Image payload (200 catalog images, WebP via sharp) | 2.5 MB | **148 KB (−94%)** — mostly stripped Photoshop/EXIF/XMP metadata |
| Index build (44k images: CLIP on GPU + colour/texture on 8 CPU workers) | — | **3 min** |
| Automated tests | 0 | **38** (20 API, 18 ML), wired into GitHub Actions |

Details and raw numbers: [`docs/benchmarks/`](docs/benchmarks/). Evaluation method: [below](#evaluation).

## Architecture

```mermaid
flowchart LR
  U[React SPA<br/>Vite] -->|REST + Firebase ID token| API[Express API<br/>Node 22]
  U -.->|sign-in| FB[(Firebase Auth)]
  API -->|verify JWT| FB
  API --> DB[(MongoDB<br/>products, carts, wishlists)]
  API -->|HTTP| ML[ML service<br/>FastAPI]
  ML --> IDX[(CLIP embeddings<br/>FAISS index<br/>colour/texture descriptors)]
  ML -.->|optional| LLM[Claude API]
  ETL[ETL: etl.py] --> CSV[products_clean.csv]
  CSV --> DB
  CSV --> BI[build_index.py] --> IDX
```

| Component | Stack | Responsibility |
|---|---|---|
| [`tatacliq/`](tatacliq/) | React 18, Vite, Firebase Auth | Shop UI, visual search, AI stylist, cart/wishlist synced to the account |
| [`tatacliq-backend/`](tatacliq-backend/) | Express, Mongoose, firebase-admin, sharp | REST API, ID-token verification, hybrid search (RRF), upload validation, image optimisation, rate limiting |
| [`ml-service/`](ml-service/) | FastAPI, PyTorch, OpenCLIP, FAISS, scikit-image, LangGraph | Embeddings, two-stage retrieval, garment-type inference, AI stylist |
| [`data-pipeline/`](data-pipeline/) | pandas, Pillow | ETL: robust parsing, validation, synthetic pricing, load + index |

### How visual search works

1. **Upload** → Express validates type/size and decodes the header with sharp (a renamed `.exe` is rejected), auto-rotates, strips EXIF, and forwards the image to the ML service.
2. **Embed** → OpenCLIP **ViT-B/32** (LAION-2B) image embedding (512-d, L2-normalised) + a **colour descriptor** (Lab a\*b\* and hue-saturation histograms over foreground pixels only — the white studio background is masked out).
3. **Stage 1 — recall**: FAISS inner-product search returns the 1,000 nearest products by CLIP cosine similarity.
4. **Garment-type inference**: the 10 nearest neighbours vote (similarity-weighted) on the article type / sub-category, so an *unlabelled* photo gets a type — e.g. "Jeans, Bottomwear, 100% agreement".
5. **Stage 2 — re-rank**: `score = 0.3·CLIP + 0.1·colour + 0.6·type_similarity` (weights grid-searched on a validation split).
6. Express hydrates the ranked ids from MongoDB and returns products with their score components (shown in the UI as "why this matched").

### Security
* Firebase **ID tokens verified server-side** with `firebase-admin` (signature, audience, issuer, expiry); `uid` comes only from the verified token — never from the request.
* Upload hardening: MIME allow-list, 5 MB cap, in-memory processing (no temp files), magic-byte decode check, pixel-count limit.
* Image optimiser accepts only a bare file name inside `IMAGES_DIR` → no path traversal or SSRF. Covered by tests.
* `helmet`, per-IP rate limits on GPU/LLM endpoints, JSON body limit, regex-escaped filters, generic 500 messages. No secrets in git.

## Evaluation

`python ml-service/evaluate.py` — 2,000 random catalog items as queries (1,000 validation for tuning, 1,000 test for reporting).
Each query's own labels are **never used for ranking** (its type is inferred from neighbours, exactly as for an uploaded photo);
labels are used only to grade results: 2 = same article type + colour, 1 = same type, 0 = otherwise.

| Method (test set, k=10) | P@10 type | P@10 type+colour | mAP@10 | nDCG@10 |
|---|---|---|---|---|
| Colour histogram only | 0.181 | 0.096 | 0.117 | 0.139 |
| Texture (LBP) only | 0.236 | 0.056 | 0.151 | 0.126 |
| CLIP only | 0.849 | 0.361 | 0.809 | 0.550 |
| CLIP + colour + texture, original weights (shipped v1) | 0.679 | 0.343 | 0.618 | 0.484 |
| + garment-type signal, original weights | 0.854 | 0.413 | 0.837 | 0.582 |
| **+ tuned weights (production)** | **0.891** | **0.428** | **0.892** | **0.604** |

Findings: the hand-set colour/texture weights of v1 made results *worse* than CLIP alone; the inferred garment-type
signal fixes this; grid search (572 configs) sets texture to 0 — LBP adds nothing at 60×80 px. The FAISS candidate cut-off
(pool = 1,000) costs nothing versus a full scan. The evaluation re-implements scoring in batch on the GPU and is checked against the
production code path (identical top-10 sets on 50/50 queries).

Caveat: the catalog contains near-duplicate listings, which flatters every method equally; the comparisons are what matter.

### Backbone choice: CLIP vs SigLIP vs fashion-tuned SigLIP

`python ml-service/benchmarks/compare_models.py` — same 5,977-item stratified subset for every model, CLIP-only retrieval.

| Model | Dim | Encode img/s (RTX 4050) | Image→image nDCG@10 | Text→image P@10 type | Text→image nDCG@10 |
|---|---|---|---|---|---|
| **OpenCLIP ViT-B/32 (LAION-2B)** — used | 512 | **364** | 0.509 | 0.688 | 0.619 |
| SigLIP ViT-B/16 (WebLI) | 768 | 145 | 0.501 | 0.721 | 0.637 |
| Marqo fashion-SigLIP | 768 | 142 | 0.525 | 0.695 | 0.639 |

The SigLIP variants gain at most 1–3 points (plain SigLIP is lower for image→image) for 2.5× slower encoding and 1.5× larger
vectors, so ViT-B/32 stays the default; switching is one env var (`CLIP_MODEL`, `CLIP_PRETRAINED`) plus a re-index.

## Run it locally

Prerequisites: Node 20+, Python 3.11, MongoDB, the Kaggle dataset ([instructions](data-pipeline/README.md)). A GPU is optional (CPU works; indexing is slower).

```bash
# 1. Data + index
pip install -r data-pipeline/requirements.txt -r ml-service/requirements.txt
python data-pipeline/etl.py                       # -> products_clean.csv (44,441 rows)
cd ml-service && python build_index.py && cd ..   # -> ml-service/artifacts/

# 2. ML service (http://localhost:8000/docs)
cd ml-service && uvicorn app.main:app --port 8000

# 3. API (http://localhost:5000)
cd tatacliq-backend && cp .env.example .env && npm install && npm run seed && npm run dev

# 4. Web app (http://localhost:3000)
cd tatacliq && cp .env.example .env && npm install && npm run dev
```

Or everything in containers: `docker compose up --build` (after steps in [`docker-compose.yml`](docker-compose.yml)).
Optional: set `ANTHROPIC_API_KEY` for the LLM-powered stylist; without it the stylist uses its rule-based fallback.

### Tests & benchmarks
```bash
cd tatacliq-backend && npm test                   # 20 tests: auth, upload validation, traversal, query builder, RRF
cd ml-service && pytest -q                        # 18 tests: metrics, retrieval, type inference, descriptors, assistant graph
python ml-service/evaluate.py                     # retrieval quality + weight tuning
python ml-service/benchmarks/latency.py           # latency / throughput against running services
python ml-service/benchmarks/compare_models.py    # CLIP vs SigLIP vs fashion-SigLIP
```

## API

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| GET | `/api/products` | – | List with `category`, `gender`, `color`, `price_min/max`, `sort`, `page` |
| GET | `/api/products/search?q=` | – | Hybrid keyword + semantic search (RRF) |
| POST | `/api/products/search-by-image` | – | Multipart `image` → visually similar products |
| GET | `/api/products/:id/similar` | – | Similar items (cached) |
| POST | `/api/assistant/chat` | – | AI stylist `{message, history}` |
| GET/POST | `/api/wishlist`, `/api/wishlist/:id/toggle`, `/merge` | Bearer | Account wishlist |
| GET/PUT/DELETE | `/api/cart`, `POST /api/cart/merge` | Bearer | Account cart (server-side totals) |
| GET | `/api/images/optimized?src=&size=&format=` | – | Resized WebP/AVIF/JPEG, disk-cached |
| GET | `/api/health` | – | Mongo + ML status |

ML service (internal): `POST /search/image`, `POST /search/text`, `GET /similar/{id}`, `POST /assistant/chat`, `GET /health` — OpenAPI docs at `/docs`.

## Limitations & next steps
* Images are the Kaggle *small* set (60×80 px); higher-resolution images would help colour/texture signals and the UI.
* Prices are synthetic (the dataset has none) — generated deterministically per product in the ETL.
* Ground truth comes from catalog labels; a human-judged relevance set would be a better benchmark.
* Single-node caches (LRU) — would move to Redis with multiple API replicas; FAISS `flat` → `HNSW` beyond ~1M items.
* Not deployed publicly: the ML service needs ~2 GB RAM, beyond common free tiers.

## Dataset & licence
Product data and images: [Fashion Product Images (Small)](https://www.kaggle.com/datasets/paramaggarwal/fashion-product-images-small) by Param Aggarwal, Kaggle.
Academic/portfolio project; not affiliated with any retailer.
