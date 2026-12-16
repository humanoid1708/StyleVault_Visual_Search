import express from 'express'
import mongoose from 'mongoose'
import Cart from '../models/Cart.js'
import Product from '../models/Product.js'
import { requireAuth } from '../middleware/auth.js'

const router = express.Router()
router.use(requireAuth)

/** Cart is returned with product details; totals are computed server-side from DB prices. */
async function view(uid) {
  const cart = await Cart.findOne({ uid }).populate('items.product').lean()
  const items = (cart?.items || []).filter(i => i.product) // drop deleted products
  return {
    items: items.map(i => ({ ...i.product, qty: i.qty })),
    totalItems: items.reduce((s, i) => s + i.qty, 0),
    totalPrice: items.reduce((s, i) => s + i.qty * (i.product.price || 0), 0),
  }
}

/** Validate + normalise [{ productId, qty }] coming from the client. */
async function sanitise(raw) {
  const merged = new Map()
  for (const it of Array.isArray(raw) ? raw.slice(0, 100) : []) {
    const id = it?.productId || it?._id
    const qty = Math.min(Math.max(parseInt(it?.qty, 10) || 1, 1), 10)
    if (mongoose.isValidObjectId(id)) merged.set(String(id), Math.min((merged.get(String(id)) || 0) + qty, 10))
  }
  const existing = new Set((await Product.find({ _id: { $in: [...merged.keys()] } }).distinct('_id')).map(String))
  return [...merged].filter(([id]) => existing.has(id)).map(([product, qty]) => ({ product, qty }))
}

// GET /api/cart
router.get('/', async (req, res, next) => {
  try { res.json(await view(req.user.uid)) } catch (e) { next(e) }
})

// PUT /api/cart { items: [{ productId, qty }] } — replace whole cart (client is source of truth for edits)
router.put('/', async (req, res, next) => {
  try {
    const items = await sanitise(req.body?.items)
    await Cart.updateOne({ uid: req.user.uid }, { $set: { items } }, { upsert: true })
    res.json(await view(req.user.uid))
  } catch (e) { next(e) }
})

// POST /api/cart/merge { items } — add a guest cart to the saved one on login
router.post('/merge', async (req, res, next) => {
  try {
    const current = await Cart.findOne({ uid: req.user.uid }).lean()
    const combined = [
      ...(current?.items || []).map(i => ({ productId: String(i.product), qty: i.qty })),
      ...(Array.isArray(req.body?.items) ? req.body.items : []),
    ]
    const items = await sanitise(combined)
    await Cart.updateOne({ uid: req.user.uid }, { $set: { items } }, { upsert: true })
    res.json(await view(req.user.uid))
  } catch (e) { next(e) }
})

// DELETE /api/cart
router.delete('/', async (req, res, next) => {
  try {
    await Cart.updateOne({ uid: req.user.uid }, { $set: { items: [] } }, { upsert: true })
    res.json(await view(req.user.uid))
  } catch (e) { next(e) }
})

export default router
