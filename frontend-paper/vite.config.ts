import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const proxy = { '/api': 'http://127.0.0.1:' + (process.env.PAPER_API_PORT || 8000) }
export default defineConfig({
  plugins: [react()],
  server: { host: '127.0.0.1', port: 5880, strictPort: !process.env.PAPER_API_PORT, proxy },
  preview: { proxy },
})
