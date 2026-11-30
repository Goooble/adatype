import { defineConfig } from 'vite';

export default defineConfig({
  server: {
    proxy: {
      '/api': process.env.ADATYPE_API_URL || 'http://127.0.0.1:8000',
    },
  },
});
