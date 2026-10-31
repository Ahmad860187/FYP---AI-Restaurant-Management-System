import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'
import { loadEnv } from 'vite'
import { VitePWA } from 'vite-plugin-pwa'

export default defineConfig(({ mode }) => ({
  plugins: [
    react(),
    VitePWA({
      registerType: 'autoUpdate',
      manifest: {
        name: 'FYP Restaurant System',
        short_name: 'FYP Restaurant',
        description: 'Restaurant management system application foundation',
        theme_color: '#152f2c',
        background_color: '#eee6d7',
        display: 'standalone',
        icons: [
          {
            src: '/icon.svg',
            sizes: 'any',
            type: 'image/svg+xml',
            purpose: 'any',
          },
        ],
      },
    }),
  ],
  server: {
    host: '0.0.0.0',
    port: 5173,
    strictPort: true,
    proxy: {
      '/ws': {
        target:
          loadEnv(mode, '.', 'API_PROXY_TARGET').API_PROXY_TARGET ||
          'http://127.0.0.1:8000',
        ws: true,
        changeOrigin: true,
      },
      '/api': {
        target:
          loadEnv(mode, '.', 'API_PROXY_TARGET').API_PROXY_TARGET ||
          'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    css: true,
    testTimeout: 15000,
  },
}))
