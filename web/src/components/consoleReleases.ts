export const imageLabels = { web: '관리 웹', api: 'FastAPI', worker: 'CCE 워커', ansible: 'Ansible 실행기' }
export const imageRoles = Object.keys(imageLabels) as (keyof typeof imageLabels)[]
export type ConsoleRelease = {
  version: string
  source: string
  confirmed_at: string
  images: Record<keyof typeof imageLabels, string>
}

function isRelease(row: unknown): row is ConsoleRelease {
  if (!row || typeof row !== 'object') return false
  const { version, source, confirmed_at, images } = row as Partial<ConsoleRelease>
  return typeof version === 'string' && /^v\d+\.\d+\.\d+(-[A-Za-z0-9]+([.-][A-Za-z0-9]+)*)?$/.test(version)
    && typeof source === 'string' && /^[0-9a-f]{40}$/.test(source)
    && typeof confirmed_at === 'string' && Number.isFinite(Date.parse(confirmed_at))
    && !!images && imageRoles.every(role => typeof images[role] === 'string'
      && /^ghcr\.io\/albatross-1\/albatross-mgmt-(web|api)@sha256:[0-9a-f]{64}$/.test(images[role]))
}

export function parseReleases(payload: unknown): ConsoleRelease[] {
  if (!Array.isArray(payload) || payload.length > 20 || !payload.every(isRelease)) {
    throw new Error('업데이트 기록을 확인할 수 없습니다.')
  }
  return payload
}
