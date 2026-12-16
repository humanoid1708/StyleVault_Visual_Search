# StyleVault — frontend (React + Vite)

See the [project README](../README.md) for architecture and setup.

```bash
cp .env.example .env      # set VITE_API_URL and your Firebase web config
npm install
npm run dev               # http://localhost:3000
```

Key files: `src/api.js` (axios client that attaches the Firebase ID token),
`src/utils/image.js` (responsive WebP `srcset` via the backend optimizer),
`src/pages/VisualSearch.jsx`, `src/pages/Assistant.jsx`, `src/context/*` (auth, cart, wishlist sync).
