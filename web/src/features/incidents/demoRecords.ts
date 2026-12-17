import type { DemoNode, DemoWrite, Workload } from './FailoverDemo' /* FailoverDemo에서 타입 정보만 가져온다 */
import type { RecoveryRun } from '../recovery/manualRecovery' /* manualRecovery에서 타입 정보만 가져온다 */
import { atKst, seconds, statusText } from '../recovery/recoveryReport.ts' /* 모의 장애 기록에 필요한 recoveryReport.ts 모듈을 불러온다 */

export const titles = { /* 모의 장애 기록의 titles을 정한다 */
  requested: '시연 요청', accepted: 'AWS 요청 접수 확인', service_down: '서비스 중지 관측', ec2_down: 'EC2 중지 관측', /* 요청 값에 표시할 문구를 연결한다 */
  manual_request: '운영자가 EC2 시작 요청', monitor_start: '모니터링 서버가 EC2 시작 요청', systemd_restart: 'systemd 재시작 확인', /* 수동 요청 값에 표시할 문구를 연결한다 */
  db_primary_returned: '기존 Primary 쓰기·복제 확인', ec2_running: 'EC2 재기동 확인', other_response: '다른 AZ HTTP 응답 확인', restore_requested: '조기 복구 요청', /* db_primary_returned 값에 표시할 문구를 연결한다 */
  service_up: '서비스 복구 확인', web_rejoined: '재기동한 EC2의 Web 응답 확인', api_rejoined: '재기동한 EC2의 FastAPI 응답 확인', /* service_up 값에 표시할 문구를 연결한다 */
  db_promoted: '새 PostgreSQL Primary 승격', db_writer_verified: '예시 앱의 Writer 쓰기 확인', /* db_promoted 값에 표시할 문구를 연결한다 */
  db_replica_rejoined: '기존 PostgreSQL 노드 복제 재합류', completed: '시연 완료', /* db_replica_rejoined 값에 표시할 문구를 연결한다 */
  unverified: '시연 관측 결과 확인 필요', failed: '시연 요청 또는 실행 실패', /* 확인 필요 값에 표시할 문구를 연결한다 */
} /* 모의 장애 기록의 처리 범위를 닫는다 */

export type DemoEvent = { /* 모의 장애 기록에서 사용할 DemoEvent 타입을 정의한다 */
  manual_start?: boolean; replica_target?: boolean /* 수동 시작 항목에 대응하는 값을 지정한다 */
  run_id: string; kind: keyof typeof titles; action: 'service' | 'ec2'; workload?: Workload; observed_at: string /* 실행 ID 항목에 대응하는 값을 지정한다 */
  target: DemoNode; response: { node: DemoNode; http_status: number } | null; message: string | null /* 대상 항목에 대응하는 값을 지정한다 */
  standby?: DemoNode | null; db_write?: DemoWrite | null; vpc_id?: string; monitor_zone?: string | null /* Standby 항목에 대응하는 값을 지정한다 */
} /* DemoEvent의 처리 범위를 닫는다 */

export const categoryNames = { /* 모의 장애 기록의 categoryNames을 정한다 */
  service: '서비스 복구', ec2: 'EC2 복구', nginx: 'Nginx 자동 복구', database: 'PostgreSQL 장애', /* 서비스 값에 표시할 문구를 연결한다 */
  demoService: '서비스 복구 시연', demoServer: '서버 복구 시연', /* 모의 장애 서비스 값에 표시할 문구를 연결한다 */
} /* 모의 장애 기록의 처리 범위를 닫는다 */
export type Category = keyof typeof categoryNames /* 모의 장애 기록에서 사용할 Category 타입을 정의한다 */
export type DemoRecovery = { /* 모의 장애 기록에서 사용할 DemoRecovery 타입을 정의한다 */
  run_id: string /* 실행 ID 항목에 대응하는 값을 지정한다 */
  instance_id: string /* 인스턴스 ID 항목에 대응하는 값을 지정한다 */
  vpc: string /* VPC 항목에 대응하는 값을 지정한다 */
  created_at: string /* 생성 시각 항목에 대응하는 값을 지정한다 */
  status: RecoveryRun['status'] /* 상태 항목에 대응하는 값을 지정한다 */
  evidence: { server_name: string } /* 판정 근거 항목에 대응하는 값을 지정한다 */
  linkedRecovery?: string /* linkedRecovery 항목에 대응하는 값을 지정한다 */
  manual?: boolean /* 수동 항목에 대응하는 값을 지정한다 */
  manualStatus?: RecoveryRun['status'] /* 수동 상태 항목에 대응하는 값을 지정한다 */
  events: DemoEvent[] /* 이벤트 목록 항목에 대응하는 값을 지정한다 */
  category: 'demoService' | 'demoServer' /* category 항목에 대응하는 값을 지정한다 */
} /* DemoRecovery의 처리 범위를 닫는다 */

export type RecoveryRecord = RecoveryRun | DemoRecovery /* 모의 장애 기록에서 사용할 RecoveryRecord 타입을 정의한다 */
export function recordCategory(record: RecoveryRecord) { /* 모의 장애 기록에서 category를 기록한다 */
  if ('events' in record) return record.category /* 모의 장애 기록 조건에 해당하면 여기서 결과를 반환한다 */
  if (record.evidence?.origin === 'simulation') return record.action === 'start_ec2' ? 'demoServer' : 'demoService' /* record.evidence 조건에 해당하면 여기서 결과를 반환한다 */
  return record.action === 'start_ec2' ? 'ec2' : 'service' /* 모의 장애 기록의 조건 충족 여부를 반환한다 */
} /* recordCategory의 처리 범위를 닫는다 */

export function demoKey(event: DemoEvent) { /* 이벤트를 받아 모의 장애 기록의 demoKey 작업을 처리한다 */
  return JSON.stringify([event.vpc_id ?? '', event.run_id, event.target.id, event.action, event.workload ?? 'web']) /* stringify 호출 결과를 반환한다 */
} /* demoKey의 처리 범위를 닫는다 */

const finalStatuses = { completed: 'succeeded', failed: 'failed', unverified: 'verification_required' } as const /* 모의 장애 기록의 finalStatuses을 정한다 */
const order = Object.keys(titles) /* keys 호출 결과를 order 값으로 사용한다 */
const final = (event: DemoEvent): event is DemoEvent & { kind: keyof typeof finalStatuses } => /* 모의 장애 기록에서 사용할 final 함수를 정의한다 */
  Object.hasOwn(finalStatuses, event.kind) /* 모의 장애 기록에서 hasOwn을 호출한다 */

// The timeline is newest first and may start midway through the oldest run.
// Only an explicit terminal event determines the outcome. HTTP 200 alone is not a failover.
export function groupDemos(events: readonly DemoEvent[]): DemoRecovery[] { /* 모의 장애 기록에서 demos을 묶는다 */
  const groups = new Map<string, DemoEvent[]>() /* 그룹 목록 항목을 키별로 관리한다 */
  for (const event of events) { /* 모의 장애 기록에서 이벤트를 하나씩 처리한다 */
    const key = demoKey(event) /* demoKey 호출 결과를 키 값으로 사용한다 */
    const steps = groups.get(key) /* get 호출 결과를 단계 목록 값으로 사용한다 */
    if (steps) steps.push(event) /* 단계 목록 조건에 따라 모의 장애 기록 처리를 나눈다 */
    else groups.set(key, [event]) /* 앞의 조건이 맞지 않을 때 적용할 값을 선택한다 */
  } /* groupDemos의 처리 범위를 닫는다 */
  return Array.from(groups, ([key, steps]): DemoRecovery => { /* from 호출 결과를 반환한다 */
    steps.sort((a, b) => Date.parse(a.observed_at) - Date.parse(b.observed_at) || order.indexOf(a.kind) - order.indexOf(b.kind)) /* 모의 장애 기록에서 sort을 호출한다 */
    const first = steps[0] /* 지정한 위치에서 첫을 읽는다 */
    const end = steps.find(final) /* 종료 조건을 만족하는 항목을 찾는다 */
    return { /* 모의 장애 기록 처리 결과를 호출부에 반환한다 */
      run_id: key, vpc: first.vpc_id ?? '', instance_id: first.target.id, evidence: { server_name: first.target.name }, /* 실행 ID 항목에 대응하는 값을 지정한다 */
      manual: first.manual_start === true && steps.some(step => step.kind === 'manual_request'), /* 수동 항목에 대응하는 값을 지정한다 */
      category: first.action === 'ec2' ? 'demoServer' : 'demoService', /* category 항목에 대응하는 값을 지정한다 */
      created_at: first.observed_at, events: steps, /* 생성 시각 항목에 대응하는 값을 지정한다 */
      status: end ? finalStatuses[end.kind] : 'running', /* 상태 항목에 대응하는 값을 지정한다 */
    } /* groupDemos의 처리 범위를 닫는다 */
  }) /* groupDemos의 처리 범위를 닫는다 */
} /* groupDemos의 처리 범위를 닫는다 */

// A confirmed EC2 recovery and the FIS observations describe one incident.
export function combineRecords(runs: RecoveryRun[], demos: DemoRecovery[]): RecoveryRecord[] { /* 실행 목록, demos을 받아 모의 장애 기록의 combineRecords 작업을 처리한다 */
  const linked = new Set<string>() /* linked 항목의 중복을 없앤다 */
  const details = demos.map(demo => { /* 각 항목을 변환해 상세 내역을 만든다 */
    if (demo.category !== 'demoServer') return demo /* demo.category 조건에 해당하면 여기서 결과를 반환한다 */
    const manual = demo.events[0].manual_start === true /* 수동 값을 결정할 조건을 비교한다 */
    const match = runs.find(run => run.action === 'start_ec2' /* 일치 결과 조건을 만족하는 항목을 찾는다 */
      && (manual ? run.trigger_kind === 'manual' && (run.status !== 'succeeded' || run.code === 'ec2_started') /* 수동 조건도 함께 만족해야 한다 */
        : run.status === 'succeeded' && run.code === 'ec2_recovered' && run.trigger_kind === 'automatic') && run.vpc === demo.vpc && run.instance_id === demo.instance_id /* 모의 장애 기록 조건이 거짓일 때 사용할 값을 정한다 */
      && run.evidence?.origin === 'simulation' && run.evidence.drill_id === demo.events[0].run_id) /* simulation 조건도 함께 만족해야 한다 */
    if (!match) return demo /* 일치 결과 조건에 해당하면 여기서 결과를 반환한다 */
    linked.add(match.run_id) /* linked에 항목을 추가한다 */
    const events = [...demo.events] /* 모의 장애 기록의 이벤트 목록을 정한다 */
    if (manual && match.created_at && !events.some(step => step.kind === 'manual_request')) { /* 수동 값이 비교 기준과 일치하는지 확인한다 */
      events.push({ ...events[0], kind: 'manual_request', observed_at: match.created_at, /* 이벤트 목록에 항목을 추가한다 */
        standby: null, response: null, db_write: null, message: null, monitor_zone: null }) /* Standby 항목에 대응하는 값을 지정한다 */
      events.sort((a, b) => Date.parse(a.observed_at) - Date.parse(b.observed_at)) /* 모의 장애 기록에서 sort을 호출한다 */
    } /* combineRecords의 처리 범위를 닫는다 */
    return { ...demo, events, linkedRecovery: match.run_id, manual, manualStatus: manual ? match.status : undefined } /* 모의 장애 기록 처리 결과를 호출부에 반환한다 */
  }) /* combineRecords의 처리 범위를 닫는다 */
  return [...runs.filter(run => !linked.has(run.run_id)), ...details] /* 모의 장애 기록 처리 결과를 호출부에 반환한다 */
} /* combineRecords의 처리 범위를 닫는다 */

export function categoryCounts(records: RecoveryRecord[], nginx: number, database: number) { /* 기록 목록, Nginx을 받아 모의 장애 기록의 categoryCounts 작업을 처리한다 */
  const counts = { service: 0, ec2: 0, demoService: 0, demoServer: 0, nginx, database } /* 모의 장애 기록의 집계를 정한다 */
  for (const record of records) counts[recordCategory(record)]++ /* 모의 장애 기록에서 기록을 하나씩 처리한다 */
  return counts /* 집계를 호출부에 반환한다 */
} /* categoryCounts의 처리 범위를 닫는다 */

function notes(event: DemoEvent) { /* 이벤트를 받아 모의 장애 기록의 notes 작업을 처리한다 */
  const node = event.response?.node ?? event.standby ?? event.db_write?.node ?? event.target /* 모의 장애 기록의 노드를 정한다 */
  return [node.name, node.zone, event.response && 'HTTP ' + event.response.http_status, /* 모의 장애 기록 처리 결과를 호출부에 반환한다 */
    event.db_write && event.db_write.via.name + ' 경유 · 임시 쓰기와 롤백', event.monitor_zone !== node.zone && event.monitor_zone, event.message].filter(Boolean).join(' · ') /* ‘경유 · 임시 쓰기와 롤백’ 문구를 모의 장애 기록에 포함한다 */
} /* notes의 처리 범위를 닫는다 */

export function demoReport(run: DemoRecovery, stackName: string) { /* 실행, 스택 이름을 받아 모의 장애 기록의 demoReport 작업을 처리한다 */
  const events = run.events /* 모의 장애 기록의 이벤트 목록을 정한다 */
  const first = events[0] /* 지정한 위치에서 첫을 읽는다 */
  const name = run.evidence.server_name /* 모의 장애 기록의 이름을 정한다 */
  const workload = first.workload ?? 'web' /* 모의 장애 기록의 워크로드를 정한다 */
  const service = ({ web: 'Nginx', api: 'FastAPI', db: 'PostgreSQL' })[workload] /* 모의 장애 기록의 서비스를 정한다 */
  const task = categoryNames[run.category] + ' · ' + service /* 모의 장애 기록의 작업을 정한다 */
  const find = (...kinds: DemoEvent['kind'][]) => events.find(event => kinds.includes(event.kind)) /* find 조건을 만족하는 항목을 찾는다 */
  const requested = find('requested') /* find 호출 결과를 요청 값으로 사용한다 */
  const end = events.find(final) /* 종료 조건을 만족하는 항목을 찾는다 */
  const down = find('service_down', 'ec2_down') /* find 호출 결과를 down 값으로 사용한다 */
  const restored = workload === 'db' ? find('db_replica_rejoined', 'db_primary_returned') : find('service_up', 'web_rejoined', 'api_rejoined') /* 복구 값을 결정할 조건을 비교한다 */
  const peer = workload === 'db' ? find('db_writer_verified') : find('other_response') /* peer 값을 결정할 조건을 비교한다 */
  const span = (a?: DemoEvent, b?: DemoEvent) => { /* 모의 장애 기록에서 사용할 span 함수를 정의한다 */
    const value = a && b ? seconds(a.observed_at, b.observed_at) : null /* 값 값을 결정할 조건을 비교한다 */
    return value === null ? '—' : value + '초' /* 모의 장애 기록의 조건 충족 여부를 반환한다 */
  } /* span의 처리 범위를 닫는다 */
  const duration = span(requested, end) /* span 호출 결과를 경과 시간 값으로 사용한다 */
  const elapsed = span(down, restored) /* span 호출 결과를 경과 시간 값으로 사용한다 */
  const peerLabel = workload === 'db' ? 'Writer 쓰기' : '다른 AZ 응답' /* peerLabel 값을 결정할 조건을 비교한다 */
  const restoredLabel = workload === 'db' ? '기존 DB 복귀' : '원래 서버 응답' /* 복구 라벨 값을 결정할 조건을 비교한다 */
  const result = end?.message || titles[(end ?? events[events.length - 1]).kind] /* 결과 값을 결정할 조건을 비교한다 */
  const detail = run.manualStatus ? result + ' · EC2 시작 ' + statusText[run.manualStatus] : result /* 조건에 맞춰 상세 정보를 선택한다 */
  const details: [string, string | number][] = [ /* 모의 장애 기록의 상세 내역을 정한다 */
    ['작업', task], ['실행 방식', run.manual ? '모의 사고 · 서버 수동 복구' : run.linkedRecovery ? '모의 사고 · 서버 자동 복구' : '모의 사고'], ['서버 이름', name], ['대상 EC2', first.target.id], /* ‘작업’ 문구를 모의 장애 기록에 포함한다 */
    ['스택', stackName], ['VPC', run.vpc || '미확인'], ['상태', statusText[run.status]], ['작업 결과', detail], /* ‘스택’ 문구를 모의 장애 기록에 포함한다 */
    ['요청 시각 (KST)', atKst(requested?.observed_at)], ['종료 시각 (KST)', atKst(end?.observed_at)], /* ‘요청 시각’ 문구를 모의 장애 기록에 포함한다 */
    [restoredLabel, restored ? notes(restored) : '미확인'], [peerLabel, peer ? notes(peer) : '미확인'], ['작업 ID', first.run_id], /* ‘미확인’ 문구를 모의 장애 기록에 포함한다 */
  ] /* demoReport의 값 구성을 마친다 */
  const cause = run.category === 'demoService' && down?.kind === 'service_down' /* cause 값을 결정할 조건을 비교한다 */
    ? '모의 장애 시연 중 ' + service + ' 서비스 중지를 확인했습니다.' : undefined /* 모의 장애 기록 조건이 참일 때 사용할 값을 정한다 */
  const restart = find('systemd_restart') /* find 호출 결과를 재시작 값으로 사용한다 */
  const recovery = cause && down && restart && seconds(down.observed_at, restart.observed_at) !== null /* 복구 값을 결정할 조건을 비교한다 */
    ? '프로세스 중지 관측 → ' + span(down, restart) + ' 후 systemd 재시작 확인' : undefined /* 모의 장애 기록 조건이 참일 때 사용할 값을 정한다 */
  if (cause) details.push(['중단 원인', cause]) /* cause 조건에 따라 모의 장애 기록 처리를 나눈다 */
  if (recovery) details.push(['복구 근거', recovery]) /* 복구 조건에 따라 모의 장애 기록 처리를 나눈다 */
  const headers = ['단계', '시각 (KST)', '간격 (초)', '관측 기록'] /* 모의 장애 기록의 헤더를 정한다 */
  const rows = events.map((event, i) => [titles[event.kind], atKst(event.observed_at), /* 각 항목을 변환해 조회한 행을 만든다 */
    i ? seconds(events[i - 1].observed_at, event.observed_at) ?? '—' : '—', notes(event)]) /* 초를 demoReport 처리에 사용한다 */
  const note = '모의 사고의 요청과 결과, 중지와 복구를 각각 관측한 시각을 기준으로 합니다. 기록이 부족한 구간은 —로 표시합니다.' /* 모의 장애 기록의 note를 정한다 */
  return { name, task, detail, cause, recovery, headers, details, rows, duration, elapsed, note, observedLabel: '중지 관측', /* 모의 장애 기록 처리 결과를 호출부에 반환한다 */
    restoredLabel, peerLabel, peer, restored, filename: 'demo-' + first.run_id } /* 복구 라벨을 관련 항목에 포함한다 */
} /* demoReport의 처리 범위를 닫는다 */
