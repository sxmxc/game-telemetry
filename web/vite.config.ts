import { fileURLToPath, URL } from 'node:url'
import tailwind from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react(), tailwind()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  server: {
    proxy: {
      '/api': { target: process.env.TELEMETRY_API_TARGET || 'http://localhost:8000' },
      '/openapi.json': { target: process.env.TELEMETRY_API_TARGET || 'http://localhost:8000' },
      '/docs': { target: process.env.TELEMETRY_API_TARGET || 'http://localhost:8000' },
    },
  },
  test: { include: ['src/**/*.test.ts'] },
})
