import process from 'node:process'
import react from '@vitejs/plugin-react-swc'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'MGMT_')
  const environment = env.MGMT_ENV ?? (mode === 'development' ? 'dev' : 'prod')
  if (environment !== 'dev' && environment !== 'prod') {
    throw new Error('MGMT_ENV must be dev or prod')
  }
  const target = env.MGMT_API_TARGET || (environment === 'dev' ? 'http://127.0.0.1:8001' : undefined)
  const proxy = target ? { '/api': { target } } : undefined

  return {
    plugins: [react()],
    define: { __MGMT_ENV__: JSON.stringify(environment) },
    server: { proxy },
    preview: { proxy },
  }
})
