import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const API = process.env.SIGNAL_API_URL || 'http://127.0.0.1:8790'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // /api goes to the local run API (collector/cops/live_api.py). Dev and preview only; there is no
  // /api on the deployed static site, and the Live sandbox page says so when it cannot reach it.
  server: { watch: { ignored: ['**/collector/**', '**/.sandbox_runs/**'] }, proxy: { '/api': API } },
  preview: { proxy: { '/api': API } },
})
