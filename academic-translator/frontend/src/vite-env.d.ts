/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** 后端 API 前缀，默认 '/api'（走 Vite 开发代理）。 */
  readonly VITE_API_BASE_URL?: string;
  /** 开发代理指向的后端地址（仅在 vite.config.ts 中使用）。 */
  readonly VITE_BACKEND_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
