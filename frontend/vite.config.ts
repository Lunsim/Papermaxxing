import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The dev server proxies /api to FastAPI, so the browser sees one origin
// and the session cookie just works.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      // PM_API_URL lets the e2e tests point at their own backend.
      '/api': process.env.PM_API_URL ?? 'http://127.0.0.1:8000',
    },
  },
})
