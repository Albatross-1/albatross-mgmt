import process from 'node:process'
import react from '@vitejs/plugin-react-swc'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'MGMT_')
  const environment = env.MGMT_ENV ?? (mode === 'development' ? 'dev' : 'prod')
  if (environment !== 'dev' && environment !== 'prod') {
    throw new Error('MGMT_ENV must be dev or prod')
  }
  const proxy = env.MGMT_API_TARGET ? { '/api': { target: env.MGMT_API_TARGET } } : undefined

  return {
    plugins: [react()],
    define: { __MGMT_ENV__: JSON.stringify(environment) },
    server: { proxy },
    preview: { proxy },
  }
})
