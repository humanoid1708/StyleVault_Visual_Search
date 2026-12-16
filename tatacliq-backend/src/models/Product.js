import mongoose from 'mongoose'

const productSchema = new mongoose.Schema({
  product_id:      { type: String, required: true, unique: true },
  product_name:    { type: String, required: true },
  brand:           { type: String, index: true },
  gender:          { type: String, index: true },
  master_category: { type: String, index: true },
  sub_category:    { type: String, index: true },
  category:        { type: String, index: true }, // article type, e.g. "Tshirts"
  primary_color:   { type: String, index: true },
  usage:           { type: String },
  season:          { type: String },
  year:            { type: Number, index: true },
  // NOTE: the Kaggle dataset has no prices; these are deterministic synthetic prices from the ETL
  price:           { type: Number, index: true },
  mrp:             { type: Number },
  discount_pct:    { type: Number, index: true },
  description:     { type: String },
  image_url:       { type: String }, // relative, e.g. /images/15970.jpg (served by this API)
}, { timestamps: true })

// Weighted full-text index for keyword search (name matters most)
productSchema.index(
  { product_name: 'text', brand: 'text', category: 'text', primary_color: 'text', description: 'text' },
  { weights: { product_name: 10, category: 6, brand: 5, primary_color: 4, description: 1 }, name: 'product_text' },
)
// Compound index for the most common listing query (gender filter + newest sort)
productSchema.index({ gender: 1, year: -1 })

export default mongoose.model('Product', productSchema)
