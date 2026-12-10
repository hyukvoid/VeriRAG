import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Live mode: /api → FastAPI on loopback :8000 (API_CONTRACT §1). 127.0.0.1 avoids Node resolving localhost to ::1.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, strictPort: true, proxy: { '/api': 'http://127.0.0.1:8000' } },
})
