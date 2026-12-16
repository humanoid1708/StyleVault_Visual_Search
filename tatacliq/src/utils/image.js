import { API_URL } from '../api'

const API_ORIGIN = new URL(API_URL).origin
const SIZES = { thumbnail: 150, small: 300, medium: 500 }

/** Path like /images/15970.jpg from either a relative or an absolute stored URL. */
function imagePath(url) {
  if (!url) return null
  try { return new URL(url, API_ORIGIN).pathname } catch { return null }
}

/** Optimized (resized + WebP) image URL served by the backend's sharp middleware. */
export function imageSrc(url, size = 'small', format = 'webp') {
  const p = imagePath(url)
  if (!p?.startsWith('/images/')) return url
  return `${API_URL}/images/optimized?src=${encodeURIComponent(p)}&size=${size}&format=${format}`
}

/** srcset so the browser downloads the smallest variant that fits the rendered width. */
export function imageSrcSet(url) {
  if (!imagePath(url)?.startsWith('/images/')) return undefined
  return Object.entries(SIZES).map(([s, w]) => `${imageSrc(url, s)} ${w}w`).join(', ')
}
