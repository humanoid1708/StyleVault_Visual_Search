import { rateLimit } from 'express-rate-limit'

// Per-IP limits on the expensive (GPU / LLM-backed) endpoints; cheap reads stay unlimited.
// RATE_LIMIT_SCALE multiplies every limit (e.g. 100 for load tests / benchmarks).
const scale = Math.max(Number(process.env.RATE_LIMIT_SCALE || 1), 1)
const opts = { standardHeaders: 'draft-7', legacyHeaders: false, message: { error: 'Too many requests, slow down' } }
const per = limit => rateLimit({ ...opts, windowMs: 60_000, limit: limit * scale })

export const searchLimiter = per(60)
export const visualSearchLimiter = per(20)
export const assistantLimiter = per(15)
