import { config } from '../config.js'

/**
 * HTTP client for the Python ML service. Replaces the old design that spawned
 * `python query_similar.py` per request (model reload every time, hardcoded D:\ path).
 */
export class MLServiceError extends Error {
  constructor(message, status = 502) { super(message); this.status = status }
}

async function call(path, init = {}) {
  let res
  try {
    res = await fetch(`${config.mlServiceUrl}${path}`, {
      ...init,
      signal: AbortSignal.timeout(config.mlTimeoutMs),
    })
  } catch (err) {
    const timeout = err?.name === 'TimeoutError'
    throw new MLServiceError(timeout ? 'ML service timed out' : 'ML service unavailable', timeout ? 504 : 503)
  }
  const body = await res.json().catch(() => ({}))
  if (!res.ok) {
    // 4xx from the ML service (bad image etc.) is the client's fault: pass it through
    throw new MLServiceError(body.detail || `ML service error ${res.status}`, res.status < 500 ? res.status : 502)
  }
  return body
}

export const ml = {
  health: () => call('/health'),
  similar: (pid, topK = 12) => call(`/similar/${encodeURIComponent(pid)}?top_k=${topK}`),
  searchText: (query, topK = 40, filters = {}) => call('/search/text', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, top_k: topK, ...filters }),
  }),
  searchImage: (buffer, mimetype, topK = 12) => {
    const form = new FormData()
    form.append('image', new Blob([buffer], { type: mimetype }), 'query.jpg')
    form.append('top_k', String(topK))
    return call('/search/image', { method: 'POST', body: form })
  },
  chat: (message, history = []) => call('/assistant/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, history }),
  }),
}
