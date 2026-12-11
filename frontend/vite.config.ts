import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: { port: 5173, strictPort: true, proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true } } },
  build: {
    outDir: 'dist', assetsDir: 'assets',
    rollupOptions: {
      // The redesigned interface (/v2/) is built beside the original one (/) until it is accepted.
      input: { main: 'index.html', v2: 'v2.html' },
      output: {
        // One lazy 3D dependency download avoids a burst of small addon requests
        // through temporary tunnels. The rest of the app still loads separately.
        manualChunks(id) {
          if (id.replace(/\\/g, '/').includes('/node_modules/three/')) return 'three-vendor'
        },
      },
    },
  },
})
