/**
 * Load step of the ETL: products_clean.csv -> MongoDB.
 *   npm run seed
 * Idempotent (upsert by product_id) and batched with bulkWrite — the old version issued one
 * updateOne round-trip per product and generated *random* prices on every run.
 */
import 'dotenv/config'
import fs from 'fs'
import mongoose from 'mongoose'
import { parse } from 'csv-parse'
import Product from './models/Product.js'
import { config } from './config.js'

const BATCH = 1000

function toDoc(r) {
  const price = Number(r.price) || 0
  const mrp = Math.max(Number(r.mrp) || price, price)
  return {
    product_id: r.product_id,
    product_name: r.product_name,
    brand: r.brand,
    gender: r.gender,
    master_category: r.master_category,
    sub_category: r.sub_category,
    category: r.category,
    primary_color: r.primary_color,
    usage: r.usage,
    season: r.season,
    year: Number(r.year) || null,
    price,
    mrp,
    discount_pct: mrp ? Math.round((1 - price / mrp) * 100) : 0,
    description: r.description,
    image_url: `/images/${r.image_file || `${r.product_id}.jpg`}`,
  }
}

async function seed() {
  if (!fs.existsSync(config.catalogCsv)) {
    console.error(`Catalog not found at ${config.catalogCsv} — run: python data-pipeline/etl.py`)
    process.exit(1)
  }
  await mongoose.connect(config.mongoUri)
  console.log('MongoDB connected; seeding from', config.catalogCsv)
  const t0 = Date.now()
  let ops = [], total = 0, upserted = 0, modified = 0

  const flush = async () => {
    if (!ops.length) return
    const r = await Product.bulkWrite(ops, { ordered: false })
    upserted += r.upsertedCount
    modified += r.modifiedCount
    total += ops.length
    ops = []
    process.stdout.write(`\r  ${total} rows`)
  }

  const parser = fs.createReadStream(config.catalogCsv).pipe(parse({ columns: true, skip_empty_lines: true }))
  for await (const row of parser) {
    const doc = toDoc(row)
    ops.push({ updateOne: { filter: { product_id: doc.product_id }, update: { $set: doc }, upsert: true } })
    if (ops.length >= BATCH) await flush()
  }
  await flush()

  // Remove products that are no longer in the catalog (e.g. after re-running ETL on a subset)
  const ids = (await Product.distinct('product_id'))
  const keep = new Set()
  for await (const row of fs.createReadStream(config.catalogCsv).pipe(parse({ columns: true }))) keep.add(row.product_id)
  const stale = ids.filter(id => !keep.has(id))
  if (stale.length) await Product.deleteMany({ product_id: { $in: stale } })

  await Product.syncIndexes()
  console.log(`\nSeed complete in ${((Date.now() - t0) / 1000).toFixed(1)}s: ${total} rows, ${upserted} inserted, `
    + `${modified} updated, ${stale.length} stale removed`)
  await mongoose.disconnect()
}

seed().catch(err => { console.error(err); process.exit(1) })
