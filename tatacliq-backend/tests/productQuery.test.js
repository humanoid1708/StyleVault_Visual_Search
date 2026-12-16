import { test } from 'node:test'
import assert from 'node:assert/strict'
import { buildProductQuery, buildSort, pagination, exactCI } from '../src/utils/productQuery.js'

test('category=men matches Men/Unisex only — regression: old regex matched "Women"', () => {
  const q = buildProductQuery({ category: 'men' })
  assert.deepEqual(q.gender, { $in: ['Men', 'Unisex'] })
  assert.ok(!q.gender.$in.includes('Women'))
})

test('kids maps to Boys + Girls', () => {
  assert.deepEqual(buildProductQuery({ category: 'kids' }).gender, { $in: ['Boys', 'Girls'] })
})

test('article-type category is an anchored, case-insensitive match', () => {
  const { category } = buildProductQuery({ category: 'tshirts' })
  assert.ok(category.test('Tshirts'))
  assert.ok(!category.test('Tshirts Combo'))
})

test('user input is regex-escaped (no ReDoS / injection)', () => {
  const re = exactCI('a.*(b')
  assert.ok(re.test('a.*(b'))
  assert.ok(!re.test('aXXXb'))
})

test('sale maps to discount filter', () => {
  assert.deepEqual(buildProductQuery({ category: 'sale' }).discount_pct, { $gte: 40 })
})

test('price range parses ints and ignores garbage', () => {
  assert.deepEqual(buildProductQuery({ price_min: '500', price_max: '1000' }).price, { $gte: 500, $lte: 1000 })
  assert.equal(buildProductQuery({ price_min: 'abc' }).price, undefined)
})

test('sort by discount uses discount_pct, not MRP', () => {
  assert.deepEqual(buildSort('discount'), { discount_pct: -1, _id: 1 })
})

test('pagination clamps limit and page', () => {
  assert.deepEqual(pagination({ limit: '5000', page: '-3' }), { limit: 100, page: 1, skip: 0 })
  assert.deepEqual(pagination({ limit: '12', page: '3' }), { limit: 12, page: 3, skip: 24 })
})
