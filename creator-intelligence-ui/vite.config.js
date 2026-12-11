import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  base: "./",
  plugins: [react(), tailwindcss()],
  server: {
    allowedHosts: true,
    proxy: {
      "/api": "http://127.0.0.1:8503",
    },
  },
  preview: {
    allowedHosts: true,
    proxy: {
      "/api": "http://127.0.0.1:8503",
    },
  },
})
