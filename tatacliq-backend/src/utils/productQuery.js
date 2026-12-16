/**
 * Pure helpers for building MongoDB product queries — unit tested in tests/productQuery.test.js.
 */

const GENDER_ALIASES = {
  men: ['Men', 'Unisex'],
  women: ['Women', 'Unisex'],
  boys: ['Boys'],
  girls: ['Girls'],
  kids: ['Boys', 'Girls'],
  unisex: ['Unisex'],
}

export const escapeRegex = s => String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** Exact, case-insensitive match. The old code used an unanchored regex, so "men" matched "Women". */
export const exactCI = v => new RegExp(`^${escapeRegex(v)}$`, 'i')

export function genderClause(value) {
  const g = String(value).toLowerCase()
  return GENDER_ALIASES[g] ? { $in: GENDER_ALIASES[g] } : exactCI(value)
}

const int = (v, d) => (Number.isFinite(parseInt(v, 10)) ? parseInt(v, 10) : d)

export function buildProductQuery(params = {}) {
  const { category, gender, brand, q, color, price_min, price_max } = params
  const query = {}

  // `category` doubles as a nav shortcut: men / women / kids / sale, else an article type
  if (category) {
    const c = String(category).toLowerCase()
    if (GENDER_ALIASES[c]) query.gender = genderClause(c)
    else if (c === 'sale') query.discount_pct = { $gte: 40 }
    else query.category = exactCI(category)
  }
  if (gender) query.gender = genderClause(gender)
  if (brand) query.brand = exactCI(brand)
  if (color) query.primary_color = exactCI(color)
  if (q) query.$text = { $search: String(q).slice(0, 100) }

  const min = int(price_min, null)
  const max = int(price_max, null)
  if (min !== null || max !== null) {
    query.price = {}
    if (min !== null) query.price.$gte = min
    if (max !== null) query.price.$lte = max
  }
  return query
}

export function buildSort(sort) {
  switch (sort) {
    case 'price_asc': return { price: 1, _id: 1 }
    case 'price_desc': return { price: -1, _id: 1 }
    case 'discount': return { discount_pct: -1, _id: 1 } // old code sorted by MRP, not discount
    default: return { year: -1, _id: -1 } // newest collection first
  }
}

export function pagination(params = {}) {
  const limit = Math.min(Math.max(int(params.limit, 20), 1), 100)
  const page = Math.max(int(params.page, 1), 1)
  return { limit, page, skip: (page - 1) * limit }
}
