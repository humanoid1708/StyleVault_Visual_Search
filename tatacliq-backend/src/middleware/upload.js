import multer from 'multer'
import sharp from 'sharp'
import { config } from '../config.js'

const ALLOWED = new Set(['image/jpeg', 'image/png', 'image/webp'])

/**
 * Uploads are kept in memory (no temp files to leak or clean up), capped in size, and
 * filtered by declared MIME type. The declared type is client-controlled, so
 * `verifyImage` then decodes the header with sharp — a renamed .exe fails here.
 */
export const imageUpload = multer({
  storage: multer.memoryStorage(),
  limits: { fileSize: config.maxUploadBytes, files: 1 },
  fileFilter: (_req, file, cb) => {
    if (ALLOWED.has(file.mimetype)) cb(null, true)
    else cb(Object.assign(new Error('Only JPEG, PNG or WebP images are allowed'), { status: 415 }))
  },
}).single('image')

export async function verifyImage(req, res, next) {
  if (!req.file) return res.status(400).json({ error: 'No image provided (field name: image)' })
  try {
    const meta = await sharp(req.file.buffer).metadata()
    if (!meta.width || !meta.height) throw new Error('no dimensions')
    if (meta.width * meta.height > 40_000_000) return res.status(413).json({ error: 'Image dimensions too large' })
    next()
  } catch {
    return res.status(400).json({ error: 'File is not a valid image' })
  }
}

/** Translate multer errors (size limit etc.) into clean 4xx responses. */
export function uploadErrorHandler(err, _req, res, next) {
  if (err instanceof multer.MulterError) {
    const status = err.code === 'LIMIT_FILE_SIZE' ? 413 : 400
    return res.status(status).json({ error: err.code === 'LIMIT_FILE_SIZE'
      ? `Image larger than ${config.maxUploadBytes / 1024 / 1024} MB` : err.message })
  }
  if (err?.status) return res.status(err.status).json({ error: err.message })
  next(err)
}
