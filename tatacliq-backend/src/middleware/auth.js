import { initializeApp, getApps, cert, applicationDefault } from 'firebase-admin/app'
import { getAuth } from 'firebase-admin/auth'
import fs from 'fs'
import { config } from '../config.js'

/**
 * Firebase ID-token verification.
 *
 * Flow: the React app signs the user in with Firebase Auth (Google / email), gets a short-lived
 * ID token (a JWT signed by Google, ~1h expiry) via `user.getIdToken()`, and sends it as
 * `Authorization: Bearer <token>`. Here firebase-admin verifies the RS256 signature against
 * Google's public keys, plus `aud` (our project id), `iss`, and expiry. Only then do we trust
 * `uid` — it is NEVER taken from the request body or query string.
 *
 * Verifying ID tokens needs only the project id (public keys are fetched and cached by the
 * SDK); a service account is optional (FIREBASE_SERVICE_ACCOUNT=path/to/key.json).
 */
let verifier = null

function defaultVerifier() {
  if (!getApps().length) {
    const sa = process.env.FIREBASE_SERVICE_ACCOUNT
    if (sa && fs.existsSync(sa)) {
      initializeApp({ credential: cert(JSON.parse(fs.readFileSync(sa, 'utf8'))) })
    } else if (process.env.GOOGLE_APPLICATION_CREDENTIALS) {
      initializeApp({ credential: applicationDefault(), projectId: config.firebaseProjectId || undefined })
    } else {
      if (!config.firebaseProjectId) throw new Error('FIREBASE_PROJECT_ID is not set')
      initializeApp({ projectId: config.firebaseProjectId })
    }
  }
  const auth = getAuth()
  return token => auth.verifyIdToken(token, /* checkRevoked */ false)
}

/** Test seam: inject a fake verifier so tests never call Google. */
export function setTokenVerifier(fn) { verifier = fn }

function getVerifier() {
  if (!verifier) verifier = defaultVerifier()
  return verifier
}

function bearer(req) {
  const h = req.headers.authorization || ''
  const [scheme, token] = h.split(' ')
  return scheme === 'Bearer' && token ? token : null
}

export async function requireAuth(req, res, next) {
  const token = bearer(req)
  if (!token) return res.status(401).json({ error: 'Missing bearer token' })
  try {
    const decoded = await getVerifier()(token)
    req.user = { uid: decoded.uid, email: decoded.email || null }
    next()
  } catch (err) {
    const expired = err?.code === 'auth/id-token-expired'
    return res.status(401).json({ error: expired ? 'Token expired' : 'Invalid token' })
  }
}

/** Attaches req.user when a valid token is present, but never blocks the request. */
export async function optionalAuth(req, _res, next) {
  const token = bearer(req)
  if (token) {
    try {
      const decoded = await getVerifier()(token)
      req.user = { uid: decoded.uid, email: decoded.email || null }
    } catch { /* anonymous */ }
  }
  next()
}
