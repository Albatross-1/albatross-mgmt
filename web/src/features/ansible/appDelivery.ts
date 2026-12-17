export type Role = 'web' | 'api' /* 앱 자동 배포에서 사용할 Role 타입을 정의한다 */
export type Policy = { /* 앱 자동 배포에서 사용할 Policy 타입을 정의한다 */
  role: Role; enabled: boolean; version: number; current?: string | null; previous?: string | null /* 역할 항목에 대응하는 값을 지정한다 */
  latest?: string | null; checked?: string | null; reason?: string | null /* 최근 항목에 대응하는 값을 지정한다 */
} /* Policy의 처리 범위를 닫는다 */
type Status = 'queued' | 'running' | 'succeeded' | 'failed' /* 앱 자동 배포에서 사용할 Status 타입을 정의한다 */
export type Job = { id: string; role: Role; revision: string; status: Status; updated: string } /* 앱 자동 배포에서 사용할 Job 타입을 정의한다 */
export type Delivery = { vpc_id: string; apps: Policy[]; history: Job[] } /* 앱 자동 배포에서 사용할 Delivery 타입을 정의한다 */
export const names = { web: 'Web', api: 'FastAPI' } /* 앱 자동 배포의 이름 목록을 정한다 */
export const labels = { queued: '접수', running: '배포 중', succeeded: '배포 완료', failed: '배포 실패' } /* 앱 자동 배포의 라벨 목록을 정한다 */

export function progress(job: Job) { /* 작업을 받아 앱 자동 배포의 progress 작업을 처리한다 */
  return job.status === 'queued' || job.status === 'running' /* 앱 자동 배포의 조건 충족 여부를 반환한다 */
} /* progress의 처리 범위를 닫는다 */
export function summary(policy: Policy, history: Job[]) { /* 정책, 이력을 받아 앱 자동 배포의 summary 작업을 처리한다 */
  const job = history.find(j => j.role === policy.role) /* 작업 조건을 만족하는 항목을 찾는다 */
  if (job && progress(job)) return labels[job.status] /* 작업 조건에 해당하면 여기서 결과를 반환한다 */
  if (policy.reason === 'release_waiting') return '서비스 가동 및 작업 종료 대기' /* policy.reason 조건에 해당하면 여기서 결과를 반환한다 */
  if (policy.reason === 'release_unavailable') return 'GitHub 연결 재시도 중' /* policy.reason 조건에 해당하면 여기서 결과를 반환한다 */
  if (policy.reason === 'release_building') return '빌드 완료 대기' /* policy.reason 조건에 해당하면 여기서 결과를 반환한다 */
  if (policy.reason) return '배포 실패 · 인프라 콘솔 로그 확인' /* policy.reason 조건에 해당하면 여기서 결과를 반환한다 */
  return policy.enabled ? '자동 배포 켜짐' : '자동 배포 꺼짐' /* 앱 자동 배포 처리 결과를 호출부에 반환한다 */
} /* summary의 처리 범위를 닫는다 */
export function changes(before: Job[], after: Job[]) { /* 변경 전, 변경 후를 받아 앱 자동 배포의 changes 작업을 처리한다 */
  return after.filter(job => !before.some(old => old.id === job.id && /* filter 호출 결과를 반환한다 */
    (old.status === job.status || (progress(old) && progress(job))))) /* 앱 자동 배포 값과 기대값을 비교한다 */
} /* changes의 처리 범위를 닫는다 */

export function latestDeliveryJobs(history: readonly Job[]) { /* 이력을 받아 앱 자동 배포의 latestDeliveryJobs 작업을 처리한다 */
  return [...history].sort((left, right) => Date.parse(right.updated) - Date.parse(left.updated)) /* 앱 자동 배포 처리 결과를 호출부에 반환한다 */
} /* latestDeliveryJobs의 처리 범위를 닫는다 */
