import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/postcss'
import path from 'path'

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  css: {
    postcss: {
      plugins: [tailwindcss()],
    },
  },
  server: {
    // Bind to all interfaces (0.0.0.0) so http://127.0.0.1:5173 works in
    // addition to http://localhost:5173. This dodges browser HSTS rules that
    // can pin "localhost" to HTTPS and trigger ERR_SSL_PROTOCOL_ERROR.
    host: true,
    proxy: {
      '/api': 'http://localhost:8000',
      '/ws':  'http://localhost:8000',
    },
  },
})
