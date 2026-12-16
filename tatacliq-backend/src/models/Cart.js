import mongoose from 'mongoose'

const cartSchema = new mongoose.Schema({
  uid:   { type: String, required: true, unique: true }, // Firebase UID from the verified token
  items: [{
    _id:     false,
    product: { type: mongoose.Schema.Types.ObjectId, ref: 'Product', required: true },
    qty:     { type: Number, required: true, min: 1, max: 10 },
  }],
}, { timestamps: true })

export default mongoose.model('Cart', cartSchema)
