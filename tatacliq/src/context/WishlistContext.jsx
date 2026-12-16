import { createContext, useContext, useEffect, useState, useCallback } from 'react'
import { api } from '../api'
import { useAuth } from './AuthContext'

const WishlistContext = createContext(null)
const GUEST_KEY = 'wishlist_guest'

const readGuest = () => { try { return JSON.parse(localStorage.getItem(GUEST_KEY)) || [] } catch { return [] } }

export function WishlistProvider({ children }) {
  const { user } = useAuth()
  const [wishlist, setWishlist] = useState([])

  // Signed in: server is the source of truth. On first load after login, merge the guest
  // wishlist into the account so nothing saved before signing in is lost.
  useEffect(() => {
    if (!user) { setWishlist(readGuest()); return }
    const guest = readGuest()
    const req = guest.length
      ? api.post('/wishlist/merge', { productIds: guest.map(p => p._id) }).then(r => { localStorage.removeItem(GUEST_KEY); return r })
      : api.get('/wishlist')
    req.then(r => setWishlist(r.data.products || [])).catch(() => setWishlist([]))
  }, [user])

  const toggle = useCallback(async (product) => {
    if (!user) {
      setWishlist(prev => {
        const next = prev.some(p => p._id === product._id)
          ? prev.filter(p => p._id !== product._id)
          : [...prev, product]
        localStorage.setItem(GUEST_KEY, JSON.stringify(next))
        return next
      })
      return
    }
    // optimistic update, reconciled with the server response
    setWishlist(prev => prev.some(p => p._id === product._id) ? prev.filter(p => p._id !== product._id) : [...prev, product])
    try {
      const r = await api.post(`/wishlist/${product._id}/toggle`)
      setWishlist(r.data.products || [])
    } catch {
      api.get('/wishlist').then(r => setWishlist(r.data.products || [])).catch(() => {})
    }
  }, [user])

  const isWishlisted = (id) => wishlist.some(p => p._id === id)

  return (
    <WishlistContext.Provider value={{ wishlist, toggle, isWishlisted }}>
      {children}
    </WishlistContext.Provider>
  )
}

export const useWishlist = () => useContext(WishlistContext)
