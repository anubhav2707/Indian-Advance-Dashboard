import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
      'buffer/': 'buffer',
    },
  },
  optimizeDeps: {
    include: ['react-plotly.js', 'plotly.js'],
    esbuildOptions: {
      target: 'esnext',
      platform: 'browser',
      define: { global: 'globalThis' },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': { target: 'http://localhost:8001', changeOrigin: true },
      '/impact-engine': {
        target: 'http://127.0.0.1:8080',
        changeOrigin: true,
        rewrite: (p: string) => p.replace(/^\/impact-engine/, ''),
      },
    },
  },
})
