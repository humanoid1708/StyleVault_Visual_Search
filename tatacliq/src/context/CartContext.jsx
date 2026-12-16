import { createContext, useContext, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { useAuth } from './AuthContext'

const CartContext = createContext(null)
const GUEST_KEY = 'cart_guest'
const readGuest = () => { try { return JSON.parse(localStorage.getItem(GUEST_KEY)) || [] } catch { return [] } }
const toPayload = items => items.map(i => ({ productId: i._id, qty: i.qty }))

export function CartProvider({ children }) {
  const { user } = useAuth()
  const [cart, setCart] = useState([])
  const syncTimer = useRef(null)

  // Signed in: load the saved cart (merging any guest cart into it). Guest: localStorage.
  useEffect(() => {
    if (!user) { setCart(readGuest()); return }
    const guest = readGuest()
    const req = guest.length
      ? api.post('/cart/merge', { items: toPayload(guest) }).then(r => { localStorage.removeItem(GUEST_KEY); return r })
      : api.get('/cart')
    req.then(r => setCart(r.data.items || [])).catch(() => setCart([]))
  }, [user])

  // Persist: guests to localStorage immediately; users to the API, debounced so rapid
  // +/- clicks become one PUT. Prices/totals shown at checkout come from the server.
  const save = (items) => {
    setCart(items)
    if (!user) { localStorage.setItem(GUEST_KEY, JSON.stringify(items)); return }
    clearTimeout(syncTimer.current)
    syncTimer.current = setTimeout(() => {
      api.put('/cart', { items: toPayload(items) }).catch(() => {})
    }, 400)
  }

  const addToCart = (product, qty = 1) => {
    const existing = cart.find(i => i._id === product._id)
    save(existing
      ? cart.map(i => i._id === product._id ? { ...i, qty: Math.min(i.qty + qty, 10) } : i)
      : [...cart, { ...product, qty }])
  }
  const removeFromCart = (id) => save(cart.filter(i => i._id !== id))
  const updateQty = (id, qty) => {
    if (qty < 1) return removeFromCart(id)
    save(cart.map(i => i._id === id ? { ...i, qty: Math.min(qty, 10) } : i))
  }
  const clearCart = () => save([])

  const totalItems = cart.reduce((s, i) => s + i.qty, 0)
  const totalPrice = cart.reduce((s, i) => s + (i.price * i.qty), 0)
  const isInCart = (id) => cart.some(i => i._id === id)

  return (
    <CartContext.Provider value={{ cart, addToCart, removeFromCart, updateQty, clearCart, totalItems, totalPrice, isInCart }}>
      {children}
    </CartContext.Provider>
  )
}

export const useCart = () => useContext(CartContext)
