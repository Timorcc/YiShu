import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

// 端口约定（AGENTS.md）：前端 dev 5175 / 后端 API 8100（避开 lingshu 对照项目）
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5175,
    proxy: {
      '/api': 'http://127.0.0.1:8100', // dev 代理：前端同源调 API，免 CORS 配置
    },
  },
})
