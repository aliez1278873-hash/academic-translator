import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

export default defineConfig(({ mode }) => {
  // 用 loadEnv 读取 .env 文件，避免依赖 Node 的 process 类型
  const env = loadEnv(mode, process.cwd?.() ?? '.', 'VITE_');
  const backendUrl = env.VITE_BACKEND_URL || 'http://127.0.0.1:8000';

  return {
    plugins: [
      react(), tailwindcss(),
      {
        name: 'bundle-pdf-character-maps',
        apply: 'build',
        generateBundle() {
          const directory = fileURLToPath(new URL('./node_modules/pdfjs-dist/cmaps/', import.meta.url));
          for (const name of readdirSync(directory)) {
            this.emitFile({ type: 'asset', fileName: 'pdf-cmaps/' + name, source: readFileSync(join(directory, name)) });
          }
        },
      },
    ],
    server: {
      port: 5173,
      strictPort: false,
      proxy: {
        // 开发环境把 /api 代理到后端，避免 CORS，并让前端只使用相对路径
        '/api': {
          target: backendUrl,
          changeOrigin: true,
        },
      },
    },
    build: {
      outDir: 'dist',
      sourcemap: false,
      chunkSizeWarningLimit: 1500,
      rollupOptions: {
        output: {
          manualChunks: {
            // PDF.js 体积较大，单独分包，避免主包过大影响首屏
            pdfjs: ['pdfjs-dist'],
          },
        },
      },
    },
    optimizeDeps: {
      include: ['pdfjs-dist'],
    },
    preview: {
      port: 4173,
      strictPort: false,
      // `vite preview` 不会读取 server.proxy，因此必须单独配置：
      // Docker 部署时前端以生产构建 + preview 提供服务，/api 需要转发到后端容器。
      proxy: {
        '/api': {
          target: backendUrl,
          changeOrigin: true,
        },
      },
    },
  };
});
