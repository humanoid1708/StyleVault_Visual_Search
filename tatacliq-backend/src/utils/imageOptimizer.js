import sharp from 'sharp'
import fs from 'fs'
import path from 'path'
import crypto from 'crypto'
import { config } from '../config.js'

// Responsive variants. Catalog source images are 60x80, so `withoutEnlargement` means the
// larger sizes return the original dimensions re-encoded (smaller bytes, never blurrier).
export const IMAGE_SIZES = {
  thumbnail: { width: 150, height: 200 },
  small: { width: 300, height: 400 },
  medium: { width: 500, height: 667 },
  large: { width: 800, height: 1067 },
}

fs.mkdirSync(config.imageCacheDir, { recursive: true })

const inflight = new Map() // de-duplicate concurrent requests for the same variant

export function cacheKey(file, size, format) {
  const { mtimeMs } = fs.statSync(file)
  return crypto.createHash('md5').update(`${file}|${mtimeMs}|${size}|${format}`).digest('hex')
}

export async function optimizeImage(file, size, format = 'webp') {
  const { width, height } = IMAGE_SIZES[size] || IMAGE_SIZES.medium
  const out = path.join(config.imageCacheDir, `${cacheKey(file, size, format)}.${format}`)
  if (fs.existsSync(out)) return out
  if (inflight.has(out)) return inflight.get(out)

  const job = (async () => {
    let img = sharp(file).resize(width, height, { fit: 'inside', withoutEnlargement: true })
    if (format === 'webp') img = img.webp({ quality: 80, effort: 4 })
    else if (format === 'avif') img = img.avif({ quality: 55 })
    else img = img.jpeg({ quality: 82, progressive: true, mozjpeg: true })
    const tmp = `${out}.${process.pid}.tmp`
    await img.toFile(tmp)
    fs.renameSync(tmp, out) // atomic: readers never see a half-written file
    return out
  })().finally(() => inflight.delete(out))
  inflight.set(out, job)
  return job
}
