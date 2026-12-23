import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  base: './',
  build: { outDir: '../web', emptyOutDir: true },
  server: { port: 29913, proxy: { '/admin': 'http://127.0.0.1:29656' } },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.ts'],
  },
})
