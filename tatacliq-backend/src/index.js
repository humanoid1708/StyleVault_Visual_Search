import 'dotenv/config'
import mongoose from 'mongoose'
import { config } from './config.js'
import { createApp } from './app.js'

const app = createApp()

mongoose.connect(config.mongoUri)
  .then(() => {
    console.log('MongoDB connected')
    const server = app.listen(config.port, () => console.log(`API on http://localhost:${config.port}  (ML: ${config.mlServiceUrl})`))
    const shutdown = () => server.close(() => mongoose.disconnect().then(() => process.exit(0)))
    process.on('SIGTERM', shutdown)
    process.on('SIGINT', shutdown)
  })
  .catch(err => { console.error('MongoDB connection error:', err.message); process.exit(1) })
