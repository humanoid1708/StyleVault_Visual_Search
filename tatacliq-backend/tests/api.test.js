import { test, before } from 'node:test'
import assert from 'node:assert/strict'
import request from 'supertest'
import { createApp } from '../src/app.js'
import { setTokenVerifier } from '../src/middleware/auth.js'
import express from 'express'
import { requireAuth } from '../src/middleware/auth.js'

let app
before(() => {
  // Fake Firebase verifier: "good-token" is valid, anything else is rejected like a bad signature
  setTokenVerifier(async token => {
    if (token === 'good-token') return { uid: 'user-123', email: 'u@example.com' }
    throw Object.assign(new Error('bad'), { code: token === 'expired' ? 'auth/id-token-expired' : 'auth/argument-error' })
  })
  app = createApp()
})

test('protected routes reject missing tokens', async () => {
  for (const path of ['/api/wishlist', '/api/cart']) {
    const r = await request(app).get(path)
    assert.equal(r.status, 401)
  }
})

test('uid in query string is ignored (old insecure pattern)', async () => {
  const r = await request(app).get('/api/wishlist?uid=victim')
  assert.equal(r.status, 401)
})

test('invalid and expired tokens are rejected with distinct messages', async () => {
  const bad = await request(app).get('/api/cart').set('Authorization', 'Bearer forged')
  assert.equal(bad.status, 401)
  assert.equal(bad.body.error, 'Invalid token')
  const exp = await request(app).get('/api/cart').set('Authorization', 'Bearer expired')
  assert.equal(exp.body.error, 'Token expired')
})

test('requireAuth exposes the verified uid', async () => {
  const mini = express().get('/me', requireAuth, (req, res) => res.json(req.user))
  const r = await request(mini).get('/me').set('Authorization', 'Bearer good-token')
  assert.equal(r.status, 200)
  assert.equal(r.body.uid, 'user-123')
})

test('visual search requires an image', async () => {
  const r = await request(app).post('/api/products/search-by-image')
  assert.equal(r.status, 400)
})

test('visual search rejects non-image MIME types', async () => {
  const r = await request(app).post('/api/products/search-by-image')
    .attach('image', Buffer.from('%PDF-1.4'), { filename: 'x.pdf', contentType: 'application/pdf' })
  assert.equal(r.status, 415)
})

test('visual search rejects files that only pretend to be images', async () => {
  const r = await request(app).post('/api/products/search-by-image')
    .attach('image', Buffer.from('definitely not a jpeg'), { filename: 'x.jpg', contentType: 'image/jpeg' })
  assert.equal(r.status, 400)
})

test('optimized-image endpoint blocks path traversal and remote URLs', async () => {
  for (const src of ['../../tatacliq-backend/.env', '/images/../../secret.jpg', 'http://evil.example/x.jpg']) {
    const r = await request(app).get('/api/images/optimized').query({ src })
    assert.equal(r.status, 400, src)
  }
})

test('unknown API routes return JSON 404', async () => {
  const r = await request(app).get('/api/nope')
  assert.equal(r.status, 404)
})
