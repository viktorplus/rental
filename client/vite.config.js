import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The dev server passes /api/... to Django: the page and the API share one origin, so no CORS is needed.
// VITE_API_TARGET points to another Django, e.g. VITE_API_TARGET=http://127.0.0.1:8769 npm run dev
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': process.env.VITE_API_TARGET ?? 'http://127.0.0.1:8000',
    },
  },
})
