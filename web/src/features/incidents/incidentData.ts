import { managementFetch } from '../../api/client.ts' /* 사고 내역에 필요한 client.ts 모듈을 불러온다 */
import { scopedApi } from '../stacks/stackScope' /* 사고 내역에 필요한 stackScope 모듈을 불러온다 */
export const incidentStages = { /* 사고 내역의 incidentStages을 정한다 */
  outage: { label: '장애 발생', interval: '장애 발생' }, /* outage 값에 표시할 문구를 연결한다 */
  detected: { label: '장애 감지', interval: '감지' }, /* 감지 값에 표시할 문구를 연결한다 */
  restore_started: { label: '백업 복원 시작', interval: '복원 준비' }, /* 복원 시작 값에 표시할 문구를 연결한다 */
  restore_verified: { label: '백업 복원 확인', interval: '백업 복원' }, /* restore_verified 값에 표시할 문구를 연결한다 */
  dns_started: { label: 'DNS 전환 시작', interval: '전환 준비' }, /* DNS 시작 값에 표시할 문구를 연결한다 */
  dns_confirmed: { label: 'DNS 전환 확인', interval: 'DNS 전환' }, /* dns_confirmed 항목에 대응하는 값을 지정한다 */
  app_verified: { label: '앱 정상화 확인', interval: '앱 확인' }, /* app_verified 값에 표시할 문구를 연결한다 */
  failed: { label: '복구 작업 실패', interval: '실패 발생까지' }, /* 실패 값에 표시할 문구를 연결한다 */
} as const /* 사고 내역의 처리 단계를 마친다 */

type Stage = keyof typeof incidentStages /* 사고 내역에서 사용할 Stage 타입을 정의한다 */

export type Incident = { /* 사고 내역에서 사용할 Incident 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  environment: 'dev' | 'prod' /* 실행 환경 항목에 대응하는 값을 지정한다 */
  project: string /* 프로젝트 항목에 대응하는 값을 지정한다 */
  region: string /* 리전 항목에 대응하는 값을 지정한다 */
  vpc_id: string /* VPC ID 항목에 대응하는 값을 지정한다 */
  primary_id: string /* Primary ID 항목에 대응하는 값을 지정한다 */
  target_id: string /* 대상 ID 항목에 대응하는 값을 지정한다 */
  outage_at: string | null /* outage_at 항목에 대응하는 값을 지정한다 */
  detected_at: string /* 감지 시각 항목에 대응하는 값을 지정한다 */
  target_rto_seconds: number | null /* target_rto_seconds 항목에 대응하는 값을 지정한다 */
  target_rpo_seconds: number | null /* target_rpo_seconds 항목에 대응하는 값을 지정한다 */
  backup_id: string | null /* 백업 ID 항목에 대응하는 값을 지정한다 */
  backup_created_at: string | null /* 백업 생성 시각 항목에 대응하는 값을 지정한다 */
  phase: Exclude<Stage, 'outage'> /* 단계 항목에 대응하는 값을 지정한다 */
  dns_ready_at: string | null /* DNS 준비 여부 시각 항목에 대응하는 값을 지정한다 */
  recovered_at: string | null /* recovered_at 항목에 대응하는 값을 지정한다 */
  recovery_seconds: number | null /* 복구 초 항목에 대응하는 값을 지정한다 */
  estimated_loss_seconds: number | null /* estimated_loss_seconds 항목에 대응하는 값을 지정한다 */
} /* Incident의 처리 범위를 닫는다 */

export type IncidentEvent = { /* 사고 내역에서 사용할 IncidentEvent 타입을 정의한다 */
  id: number /* ID 항목에 대응하는 값을 지정한다 */
  kind: Stage /* 유형 항목에 대응하는 값을 지정한다 */
  occurred_at: string /* occurred_at 항목에 대응하는 값을 지정한다 */
  source: string /* 원본 항목에 대응하는 값을 지정한다 */
  subject: string /* subject 항목에 대응하는 값을 지정한다 */
  evidence: string | null /* 판정 근거 항목에 대응하는 값을 지정한다 */
} /* IncidentEvent의 처리 범위를 닫는다 */

export type IncidentDetail = { /* 사고 내역에서 사용할 IncidentDetail 타입을 정의한다 */
  incident: Incident /* 사고 항목에 대응하는 값을 지정한다 */
  events: IncidentEvent[] /* 이벤트 목록 항목에 대응하는 값을 지정한다 */
  cce: { node_id: string; checked_at: string; passed: number; failed: number; unknown: number } | null /* CCE 항목에 대응하는 값을 지정한다 */
  cce_unavailable: boolean /* cce_unavailable 항목에 대응하는 값을 지정한다 */
} /* IncidentDetail의 처리 범위를 닫는다 */

export function incidentHref(report: boolean, id?: string | null) { /* 보고서, ID를 받아 사고 내역의 incidentHref 작업을 처리한다 */
  const base = report ? '#reports/incident' : '#incidents' /* 조건에 맞춰 base를 선택한다 */
  return id ? `${base}/${encodeURIComponent(id)}` : base /* 사고 내역 처리 결과를 호출부에 반환한다 */
} /* incidentHref의 처리 범위를 닫는다 */

async function readIncidents<T>(path: string, signal: AbortSignal): Promise<T> { /* 사고 내역에서 사고 목록을 읽는다 */
  const response = await managementFetch(scopedApi(path), { signal }) /* 비동기 작업을 마친 뒤 응답을 받는다 */
  if (response.status === 404) throw new Error('사고 기록을 찾지 못했습니다.') /* response.status 값이 비교 기준과 일치하는지 확인한다 */
  if (!response.ok) { /* HTTP 응답이 성공 범위인지 확인한다 */
    const error = await response.json().catch(() => undefined) /* 비동기 작업을 마친 뒤 오류를 받는다 */
    const message = error?.detail?.message ?? error?.detail /* 사고 내역의 메시지를 정한다 */
    throw new Error(typeof message === 'string' ? message : '사고 기록을 조회하지 못했습니다.') /* 사고 내역 오류를 호출한 곳에 전달한다 */
  } /* readIncidents의 처리 범위를 닫는다 */
  return response.json() /* json 호출 결과를 반환한다 */
} /* readIncidents의 처리 범위를 닫는다 */

function incidentVpcQuery(vpcId?: string) { /* VPC ID를 받아 사고 내역의 incidentVpcQuery 작업을 처리한다 */
  return vpcId ? '?' + new URLSearchParams({ vpc_id: vpcId }) : '' /* 사고 내역 처리 결과를 호출부에 반환한다 */
} /* incidentVpcQuery의 처리 범위를 닫는다 */

export function listIncidents(signal: AbortSignal, vpcId?: string) { /* 사고 내역에서 사고 목록을 나열한다 */
  return readIncidents<Incident[]>('/api/incidents' + incidentVpcQuery(vpcId), signal) /* 사고 내역 처리 결과를 호출부에 반환한다 */
} /* listIncidents의 처리 범위를 닫는다 */

export function getIncident(id: string, signal: AbortSignal, vpcId?: string) { /* 사고 내역에서 사고를 가져온다 */
  return readIncidents<IncidentDetail>(`/api/incidents/${encodeURIComponent(id)}` + incidentVpcQuery(vpcId), signal) /* 사고 내역 처리 결과를 호출부에 반환한다 */
} /* getIncident의 처리 범위를 닫는다 */

export function duration(seconds: number | null) { /* 초를 받아 사고 내역의 duration 작업을 처리한다 */
  if (seconds === null) return '—' /* 초 값이 있는지 확인한다 */
  const rounded = Math.ceil(seconds) /* ceil 호출 결과를 rounded 값으로 사용한다 */
  const hours = Math.floor(rounded / 3600) /* floor 호출 결과를 hours 값으로 사용한다 */
  const minutes = Math.floor((rounded % 3600) / 60) /* floor 호출 결과를 분 값으로 사용한다 */
  const rest = rounded % 60 /* 사고 내역의 rest을 정한다 */
  return [hours ? `${hours}시간` : '', minutes ? `${minutes}분` : '', rest || !rounded ? `${rest}초` : ''].filter(Boolean).join(' ') /* 사고 내역 처리 결과를 호출부에 반환한다 */
} /* duration의 처리 범위를 닫는다 */

const kst = new Intl.DateTimeFormat('ko-KR', { /* 사고 내역의 kst을 정한다 */
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', /* year 항목에 대응하는 값을 지정한다 */
  hourCycle: 'h23', timeZone: 'Asia/Seoul', /* hourCycle 항목에 대응하는 값을 지정한다 */
}) /* 사고 내역의 처리 범위를 닫는다 */

export function incidentDate(at: string | null) { /* 시각을 받아 사고 내역의 incidentDate 작업을 처리한다 */
  return at ? kst.format(Date.parse(at)) : '—' /* 사고 내역 처리 결과를 호출부에 반환한다 */
} /* incidentDate의 처리 범위를 닫는다 */

export function incidentState({ phase }: Incident) { /* 사고 내역에서 incidentState 작업을 처리한다 */
  if (phase === 'app_verified') return { label: '복구 완료', tone: 'good' } as const /* 단계 조건에 해당하면 여기서 결과를 반환한다 */
  if (phase === 'failed') return { label: '복구 실패', tone: 'bad' } as const /* 단계 조건에 해당하면 여기서 결과를 반환한다 */
  if (phase === 'dns_confirmed') return { label: '앱 확인 대기', tone: 'blue' } as const /* 단계 조건에 해당하면 여기서 결과를 반환한다 */
  return { label: '복구 진행 중', tone: 'blue' } as const /* 사고 내역 처리 결과를 호출부에 반환한다 */
} /* incidentState의 처리 범위를 닫는다 */

export function objectiveStatus(measured: number | null, target: number | null) { /* measured, 대상을 받아 사고 내역의 objectiveStatus 작업을 처리한다 */
  if (target === null) return { label: '목표 미설정', tone: 'muted' } as const /* 대상 값이 있는지 확인한다 */
  if (measured === null) return { label: '미확인', tone: 'muted' } as const /* measured 값이 있는지 확인한다 */
  return measured <= target ? { label: '목표 달성', tone: 'good' } as const : { label: '목표 초과', tone: 'bad' } as const /* 사고 내역 처리 결과를 호출부에 반환한다 */
} /* objectiveStatus의 처리 범위를 닫는다 */

export function eventDurations(events: IncidentEvent[]) { /* 이벤트 목록을 받아 사고 내역의 eventDurations 작업을 처리한다 */
  return events.map((event, index) => ({ /* map 호출 결과를 반환한다 */
    event, /* 이벤트를 관련 항목에 포함한다 */
    seconds: index ? (Date.parse(event.occurred_at) - Date.parse(events[index - 1].occurred_at)) / 1000 : null, /* 초 항목에 대응하는 값을 지정한다 */
  })) /* eventDurations의 처리 범위를 닫는다 */
} /* eventDurations의 처리 범위를 닫는다 */

export function cceUnavailable(detail: IncidentDetail) { /* 상세 정보를 받아 사고 내역의 cceUnavailable 작업을 처리한다 */
  return detail.cce_unavailable ? '현재 CCE 결과를 조회할 수 없습니다.' : '복구 EC2의 점검 결과가 없습니다.' /* 사고 내역 처리 결과를 호출부에 반환한다 */
} /* cceUnavailable의 처리 범위를 닫는다 */
