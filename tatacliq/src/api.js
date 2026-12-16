import axios from 'axios'
import { auth } from './firebase'

export const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:5000/api'

/**
 * Shared axios client. When a user is signed in, every request carries their Firebase ID
 * token (`Authorization: Bearer <jwt>`); the backend verifies it with firebase-admin.
 * getIdToken() returns a cached token and transparently refreshes it before expiry (~1h).
 */
export const api = axios.create({ baseURL: API_URL, timeout: 30000 })

api.interceptors.request.use(async cfg => {
  const user = auth.currentUser
  if (user) cfg.headers.Authorization = `Bearer ${await user.getIdToken()}`
  return cfg
})
