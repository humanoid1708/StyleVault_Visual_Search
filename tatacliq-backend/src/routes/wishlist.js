import express from 'express'
import mongoose from 'mongoose'
import Wishlist from '../models/Wishlist.js'
import Product from '../models/Product.js'
import { requireAuth } from '../middleware/auth.js'

const router = express.Router()
router.use(requireAuth) // every route below has a verified req.user.uid

const populated = uid => Wishlist.findOne({ uid }).populate('products').lean()
const validId = id => mongoose.isValidObjectId(id)

// GET /api/wishlist
router.get('/', async (req, res, next) => {
  try {
    const w = await populated(req.user.uid)
    res.json({ products: w?.products || [] })
  } catch (e) { next(e) }
})

// POST /api/wishlist/:productId/toggle — add if absent, remove if present
router.post('/:productId/toggle', async (req, res, next) => {
  try {
    const { productId } = req.params
    if (!validId(productId)) return res.status(400).json({ error: 'Invalid product id' })
    if (!(await Product.exists({ _id: productId }))) return res.status(404).json({ error: 'Product not found' })

    const removed = await Wishlist.findOneAndUpdate(
      { uid: req.user.uid, products: productId },
      { $pull: { products: productId } },
    )
    if (!removed) {
      await Wishlist.updateOne(
        { uid: req.user.uid },
        { $addToSet: { products: productId } },
        { upsert: true },
      )
    }
    const w = await populated(req.user.uid)
    res.json({ products: w?.products || [], added: !removed })
  } catch (e) { next(e) }
})

// POST /api/wishlist/merge { productIds: [] } — merge a guest (localStorage) wishlist on login
router.post('/merge', async (req, res, next) => {
  try {
    const ids = (Array.isArray(req.body?.productIds) ? req.body.productIds : []).filter(validId).slice(0, 200)
    if (ids.length) {
      const existing = await Product.find({ _id: { $in: ids } }).distinct('_id')
      await Wishlist.updateOne({ uid: req.user.uid }, { $addToSet: { products: { $each: existing } } }, { upsert: true })
    }
    const w = await populated(req.user.uid)
    res.json({ products: w?.products || [] })
  } catch (e) { next(e) }
})

export default router
