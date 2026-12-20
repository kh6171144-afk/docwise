import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const proxy = {
  // Keep the frontend Host so FastAPI can check it against the browser Origin.
  '/api': { target: 'http://127.0.0.1:8000', changeOrigin: false },
}

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Wait for writes in the synced workspace to settle before refreshing React modules.
    watch: { awaitWriteFinish: { stabilityThreshold: 200, pollInterval: 50 } },
    proxy,
  },
  preview: { proxy },
})
