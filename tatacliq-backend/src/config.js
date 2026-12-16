import path from 'path'
import { fileURLToPath } from 'url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const repoRoot = path.resolve(__dirname, '../..')

// Every path / URL comes from env with a sensible local default — nothing machine-specific.
export const config = {
  port: Number(process.env.PORT || 5000),
  mongoUri: process.env.MONGO_URI || 'mongodb://127.0.0.1:27017/stylevault',
  mlServiceUrl: (process.env.ML_SERVICE_URL || 'http://127.0.0.1:8000').replace(/\/$/, ''),
  mlTimeoutMs: Number(process.env.ML_TIMEOUT_MS || 15000),
  imagesDir: path.resolve(process.env.IMAGES_DIR || path.join(repoRoot, 'data-pipeline/raw/images')),
  imageCacheDir: path.resolve(process.env.IMAGE_CACHE_DIR || path.join(repoRoot, 'image-cache')),
  catalogCsv: path.resolve(process.env.CATALOG_CSV || path.join(repoRoot, 'data-pipeline/products_clean.csv')),
  firebaseProjectId: process.env.FIREBASE_PROJECT_ID || '',
  corsOrigins: [
    'http://localhost:3000', 'http://localhost:5173',
    ...(process.env.FRONTEND_URL || '').split(',').map(s => s.trim()),
  ].filter(Boolean),
  maxUploadBytes: Number(process.env.MAX_UPLOAD_MB || 5) * 1024 * 1024,
}
