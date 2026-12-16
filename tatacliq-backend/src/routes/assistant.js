import express from 'express'
import Product from '../models/Product.js'
import { ml } from '../services/mlClient.js'
import { assistantLimiter } from '../middleware/rateLimit.js'

const router = express.Router()

// POST /api/assistant/chat { message, history: [{role, content}] }
router.post('/chat', assistantLimiter, async (req, res, next) => {
  try {
    const message = String(req.body?.message || '').trim()
    if (!message) return res.status(400).json({ error: 'message is required' })
    if (message.length > 500) return res.status(400).json({ error: 'message too long (max 500 chars)' })
    const history = (Array.isArray(req.body?.history) ? req.body.history : [])
      .filter(h => ['user', 'assistant'].includes(h?.role) && typeof h?.content === 'string')
      .slice(-12)
      .map(h => ({ role: h.role, content: h.content.slice(0, 2000) }))

    const out = await ml.chat(message, history)
    // Hydrate ML product ids with full catalog documents (price, image) from MongoDB
    const ids = [...out.products, ...out.outfit].map(p => String(p.p_id))
    const docs = await Product.find({ product_id: { $in: ids } }).lean()
    const byId = new Map(docs.map(d => [d.product_id, d]))
    const hydrate = list => list.map(p => {
      const d = byId.get(String(p.p_id))
      return d ? { ...d, ...(p.role ? { role: p.role } : {}) } : null
    }).filter(Boolean)

    res.json({
      reply: out.reply,
      intent: out.intent,
      products: hydrate(out.products),
      outfit: hydrate(out.outfit),
      llm_used: out.llm_used,
    })
  } catch (e) { next(e) }
})

export default router
