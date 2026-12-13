import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

const registry = process.env.REGISTRY_API_URL ?? 'http://127.0.0.1:8081';

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    proxy: {
      '/api': registry,
      '/openapi.json': registry,
      '/registry/README.md': registry,
    },
  },
});
