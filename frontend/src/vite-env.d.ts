/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** 后端地址，默认空（走 Vite 代理） */
  readonly VITE_API_BASE?: string
  /** "1" 时使用 src/mocks 样例数据 */
  readonly VITE_USE_MOCK?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
