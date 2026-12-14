export type Role = 'web' | 'api'
export type Policy = {
  role: Role; enabled: boolean; version: number; current?: string | null; previous?: string | null
  latest?: string | null; checked?: string | null; reason?: string | null
}
type Status = 'queued' | 'running' | 'succeeded' | 'failed'
export type Job = { id: string; role: Role; revision: string; status: Status; updated: string }
export type Delivery = { vpc_id: string; apps: Policy[]; history: Job[] }
export const names = { web: 'Web', api: 'FastAPI' }
export const labels = { queued: '접수', running: '배포 중', succeeded: '배포 완료', failed: '배포 실패' }

export function progress(job: Job) {
  return job.status === 'queued' || job.status === 'running'
}
export function summary(policy: Policy, history: Job[]) {
  const job = history.find(j => j.role === policy.role)
  if (job && progress(job)) return labels[job.status]
  if (policy.reason === 'release_waiting') return '서비스 가동 및 작업 종료 대기'
  if (policy.reason === 'release_unavailable') return 'GitHub 연결 재시도 중'
  if (policy.reason === 'release_building') return '빌드 완료 대기'
  if (policy.reason) return '배포 실패 · 인프라 콘솔 로그 확인'
  return policy.enabled ? '자동 배포 켜짐' : '자동 배포 꺼짐'
}
export function changes(before: Job[], after: Job[]) {
  return after.filter(job => !before.some(old => old.id === job.id &&
    (old.status === job.status || (progress(old) && progress(job)))))
}

export function latestDeliveryJobs(history: readonly Job[]) {
  return [...history].sort((left, right) => Date.parse(right.updated) - Date.parse(left.updated))
}
