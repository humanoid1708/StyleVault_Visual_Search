import express from 'express'
import cors from 'cors'
import helmet from 'helmet'
import compression from 'compression'
import mongoose from 'mongoose'
import { config } from './config.js'
import productRoutes from './routes/products.js'
import wishlistRoutes from './routes/wishlist.js'
import cartRoutes from './routes/cart.js'
import assistantRoutes from './routes/assistant.js'
import { serveOptimizedImage } from './middleware/imageOptimization.js'
import { ml } from './services/mlClient.js'

/** Builds the Express app without connecting to MongoDB or listening — so tests can import it. */
export function createApp() {
  const app = express()
  app.disable('x-powered-by')
  // Images are loaded cross-origin by the Vite dev server, so allow cross-origin resource reads
  app.use(helmet({ crossOriginResourcePolicy: { policy: 'cross-origin' } }))
  app.use(cors({ origin: config.corsOrigins }))
  app.use(compression())
  app.use(express.json({ limit: '100kb' }))

  // Original catalog images (immutable, cached for a week)
  app.use('/images', express.static(config.imagesDir, { maxAge: '7d', immutable: true, fallthrough: false }))
  app.get('/api/images/optimized', serveOptimizedImage)

  app.use('/api/products', productRoutes)
  app.use('/api/wishlist', wishlistRoutes)
  app.use('/api/cart', cartRoutes)
  app.use('/api/assistant', assistantRoutes)

  app.get('/api/health', async (_req, res) => {
    const mongo = mongoose.connection.readyState === 1 ? 'ok' : 'down'
    const mlStatus = await ml.health().then(h => h.status).catch(() => 'down')
    res.status(mongo === 'ok' ? 200 : 503).json({ status: mongo === 'ok' ? 'ok' : 'degraded', mongo, ml: mlStatus })
  })

  app.use('/api', (_req, res) => res.status(404).json({ error: 'Not found' }))

  // Central error handler: no stack traces or internal messages leak to clients
  // eslint-disable-next-line no-unused-vars
  app.use((err, _req, res, _next) => {
    if (err.status === 404 && err.expose) return res.status(404).json({ error: 'Not found' }) // static miss
    const status = err.status && err.status < 600 ? err.status : 500
    if (status >= 500) console.error(err)
    res.status(status).json({ error: status >= 500 && !err.message?.startsWith('ML service') ? 'Internal server error' : err.message })
  })
  return app
}
