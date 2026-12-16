import express from 'express'
import sharp from 'sharp'
import Product from '../models/Product.js'
import { buildProductQuery, buildSort, pagination } from '../utils/productQuery.js'
import { reciprocalRankFusion } from '../utils/rrf.js'
import { similarCache, textSearchCache } from '../utils/cache.js'
import { ml } from '../services/mlClient.js'
import { imageUpload, verifyImage, uploadErrorHandler } from '../middleware/upload.js'
import { searchLimiter, visualSearchLimiter } from '../middleware/rateLimit.js'

const router = express.Router()

/** Fetch products by product_id and keep the given (ML-ranked) order. */
async function byIdsInOrder(ids, extra = {}) {
  const docs = await Product.find({ product_id: { $in: ids.map(String) } }).lean()
  const byId = new Map(docs.map(d => [d.product_id, d]))
  return ids.map(id => byId.get(String(id))).filter(Boolean).map(d => ({ ...d, ...(extra[d.product_id] || {}) }))
}

// GET /api/products — listing with filters, sort, pagination
router.get('/', async (req, res, next) => {
  try {
    const query = buildProductQuery(req.query)
    const { limit, page, skip } = pagination(req.query)
    const [products, total] = await Promise.all([
      Product.find(query).sort(buildSort(req.query.sort)).skip(skip).limit(limit).lean(),
      Product.countDocuments(query),
    ])
    res.json({ products, total, page, pages: Math.ceil(total / limit) })
  } catch (e) { next(e) }
})

/**
 * GET /api/products/search?q=...  — HYBRID search.
 * Keyword: MongoDB weighted $text index (exact terms, brands, sizes of words).
 * Semantic: CLIP text->image vectors from the ML service ("summer outfit" finds linen shirts
 *           that never contain the word "summer").
 * Fused with Reciprocal Rank Fusion; if the ML service is down we degrade to keyword-only.
 */
router.get('/search', searchLimiter, async (req, res, next) => {
  try {
    const q = String(req.query.q || '').trim().slice(0, 100)
    if (!q) return res.json({ products: [], total: 0, mode: 'empty' })
    const limit = Math.min(parseInt(req.query.limit, 10) || 24, 60)
    const filters = buildProductQuery({ ...req.query, q: undefined })
    const mlFilters = {}
    if (req.query.gender || ['men', 'women', 'kids', 'boys', 'girls'].includes(String(req.query.category).toLowerCase())) {
      mlFilters.gender = req.query.gender || req.query.category
    }
    if (req.query.color) mlFilters.color = req.query.color

    const keywordP = Product.find({ ...filters, $text: { $search: q } }, { score: { $meta: 'textScore' } })
      .sort({ score: { $meta: 'textScore' } }).limit(60).select('product_id').lean()

    const cacheKey = JSON.stringify([q, mlFilters])
    const semanticP = textSearchCache.has(cacheKey)
      ? Promise.resolve(textSearchCache.get(cacheKey))
      : ml.searchText(q, 60, mlFilters).then(r => {
        const ids = r.results.map(x => String(x.p_id))
        textSearchCache.set(cacheKey, ids)
        return ids
      })

    const [kw, sem] = await Promise.allSettled([keywordP, semanticP])
    const keywordIds = kw.status === 'fulfilled' ? kw.value.map(d => d.product_id) : []
    const semanticIds = sem.status === 'fulfilled' ? sem.value : []
    const fused = reciprocalRankFusion([keywordIds, semanticIds]).slice(0, limit).map(f => f.id)

    const kwSet = new Set(keywordIds)
    const semSet = new Set(semanticIds)
    const extra = Object.fromEntries(fused.map(id => [id, {
      matched_by: [kwSet.has(id) && 'keyword', semSet.has(id) && 'semantic'].filter(Boolean),
    }]))
    let products = await byIdsInOrder(fused, extra)
    // apply Mongo-side filters (price etc.) to semantic hits too
    if (Object.keys(filters).length) {
      const allowed = new Set((await Product.find({ ...filters, product_id: { $in: fused } }).distinct('product_id')))
      products = products.filter(p => allowed.has(p.product_id))
    }
    res.json({
      products,
      total: products.length,
      mode: sem.status === 'fulfilled' ? (keywordIds.length ? 'hybrid' : 'semantic') : 'keyword',
    })
  } catch (e) { next(e) }
})

// POST /api/products/search-by-image — visual search (multipart field "image")
router.post('/search-by-image', visualSearchLimiter, imageUpload, uploadErrorHandler, verifyImage,
  async (req, res, next) => {
    try {
      // Normalise in memory: auto-rotate by EXIF, cap size, strip metadata (privacy: GPS etc.)
      const buffer = await sharp(req.file.buffer).rotate()
        .resize(800, 800, { fit: 'inside', withoutEnlargement: true })
        .jpeg({ quality: 90 }).toBuffer()
      const out = await ml.searchImage(buffer, 'image/jpeg', Math.min(parseInt(req.body?.top_k, 10) || 12, 50))
      const extra = Object.fromEntries(out.results.map(r => [String(r.p_id), { score: r.score, components: r.components }]))
      const products = await byIdsInOrder(out.results.map(r => r.p_id), extra)
      res.json({ products, inferred_type: out.inferred_type, timings_ms: out.timings_ms })
    } catch (e) { next(e) }
  })

// GET /api/products/:id
router.get('/:id', async (req, res, next) => {
  try {
    const { id } = req.params
    let product = await Product.findOne({ product_id: id }).lean()
    if (!product && /^[a-f0-9]{24}$/i.test(id)) product = await Product.findById(id).lean()
    if (!product) return res.status(404).json({ error: 'Product not found' })
    res.json(product)
  } catch (e) { next(e) }
})

// GET /api/products/:id/similar — live from the ML service (no stale precomputed JSON), LRU-cached
router.get('/:id/similar', async (req, res, next) => {
  try {
    const { id } = req.params
    if (!/^\d+$/.test(id)) return res.status(400).json({ error: 'Invalid product id' })
    let ranked = similarCache.get(id)
    if (!ranked) {
      try {
        ranked = (await ml.similar(id, 12)).results
      } catch (err) {
        if (err.status === 404) return res.json([])
        throw err
      }
      similarCache.set(id, ranked)
    }
    const extra = Object.fromEntries(ranked.map(r => [String(r.p_id), { score: r.score, components: r.components }]))
    res.json(await byIdsInOrder(ranked.map(r => r.p_id), extra))
  } catch (e) { next(e) }
})

export default router
