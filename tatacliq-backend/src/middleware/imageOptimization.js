import path from 'path'
import fs from 'fs'
import { optimizeImage, IMAGE_SIZES } from '../utils/imageOptimizer.js'
import { config } from '../config.js'

const FORMATS = { webp: 'image/webp', avif: 'image/avif', jpeg: 'image/jpeg' }
const SAFE_NAME = /^[A-Za-z0-9_-]+\.(jpg|jpeg|png|webp)$/

/**
 * GET /api/images/optimized?src=/images/15970.jpg&size=small&format=webp
 *
 * Resizes + re-encodes catalog images on first request with sharp and serves the cached
 * variant afterwards (disk cache keyed by file+size+format). The browser picks the size via
 * <img srcset> and the format via the Accept header fallback chain in the frontend.
 *
 * Security: only a bare file name inside IMAGES_DIR is accepted (no paths, no remote URLs),
 * so path traversal (`../../.env`) and SSRF are impossible by construction.
 */
export async function serveOptimizedImage(req, res) {
  const { src = '', size = 'medium', format = 'webp' } = req.query
  const name = path.basename(String(src))
  if (!SAFE_NAME.test(name) || !String(src).replace(/^\/?images\//, '').match(SAFE_NAME)) {
    return res.status(400).json({ error: 'src must look like /images/<id>.jpg' })
  }
  if (!IMAGE_SIZES[size]) return res.status(400).json({ error: `size must be one of ${Object.keys(IMAGE_SIZES)}` })
  if (!FORMATS[format]) return res.status(400).json({ error: `format must be one of ${Object.keys(FORMATS)}` })

  const file = path.join(config.imagesDir, name)
  if (!fs.existsSync(file)) return res.status(404).json({ error: 'Image not found' })

  try {
    const out = await optimizeImage(file, size, format)
    res.setHeader('Cache-Control', 'public, max-age=31536000, immutable')
    res.type(FORMATS[format])
    return res.sendFile(out)
  } catch (err) {
    console.warn('optimize failed, serving original:', err.message)
    res.setHeader('Cache-Control', 'public, max-age=86400')
    return res.sendFile(file)
  }
}
