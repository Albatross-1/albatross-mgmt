import type { RecoveryRun } from './manualRecovery.ts' /* manualRecovery.ts에서 타입 정보만 가져온다 */
import { atKst, seconds } from './recoveryReport.ts' /* 복구 훈련에 필요한 recoveryReport.ts 모듈을 불러온다 */

export const kinds = { fault: '모의 서비스 중지', cpu: 'CPU', memory: '메모리', combined: 'CPU + 메모리' } /* 복구 훈련의 kinds을 정한다 */
export type Kind = keyof typeof kinds /* 복구 훈련에서 사용할 Kind 타입을 정의한다 */
export type Sample = { /* 복구 훈련에서 사용할 Sample 타입을 정의한다 */
  at: string; cpu: number; memory: number; service: boolean; alb: boolean; phase: string /* 시각 항목에 대응하는 값을 지정한다 */
} /* Sample의 처리 범위를 닫는다 */
export type Drill = { /* 복구 훈련에서 사용할 Drill 타입을 정의한다 */
  run_id: string; role: 'web' | 'api' | 'db' | 'db_standby'; instance_id: string; vpc: string; name: string; kind: Kind /* 실행 ID 항목에 대응하는 값을 지정한다 */
  status: string; code: string; stop: number; created_at: string; updated_at: string /* 상태 항목에 대응하는 값을 지정한다 */
  incident_at?: string; recovery_id?: string; settings: { cpu: number; memory: number; seconds: number } /* 사고 시각 항목에 대응하는 값을 지정한다 */
  samples: Sample[] /* 측정값 목록 항목에 대응하는 값을 지정한다 */
} /* Drill의 처리 범위를 닫는다 */
export type DrillHistory = { items: Drill[]; vpc: string; count: number } /* 복구 훈련에서 사용할 DrillHistory 타입을 정의한다 */
export const activeDrill = (drill: Drill) => ['queued', 'running'].includes(drill.status) /* 복구 훈련에서 사용할 활성 훈련 함수를 정의한다 */
const states: Record<string, string> = { /* 복구 훈련의 states을 정한다 */
  queued: '접수', running: '진행 중', waiting: '복구 대기', recovered: '복구 확인', external: '외부 정상화 확인', /* 대기 값에 표시할 문구를 연결한다 */
  completed: '점검 완료', stopped: '중지됨', failed: '실행 실패', verification_required: '확인 필요', safety: '안전 종료', /* 완료 값에 표시할 문구를 연결한다 */
} /* 복구 훈련의 처리 범위를 닫는다 */
export const drillState = (drill: Drill) => drill.stop && activeDrill(drill) ? '중지 요청됨' : states[drill.status] ?? '미확인' /* 복구 훈련에서 사용할 훈련 상태 함수를 정의한다 */
export const sampleHealth = (value?: boolean) => value === true ? '정상' : value === false ? '이상' : '미확인' /* 복구 훈련에서 사용할 측정값 상태 검사 함수를 정의한다 */
export const phases: Record<string, string> = { /* 복구 훈련의 phases을 정한다 */
  started: '시작 전', running: '측정', finished: '부하 종료', stopped: '종료 후', safety: '안전 종료', /* 시작 값에 표시할 문구를 연결한다 */
  service_failed: '서비스 응답 실패', /* 서비스 실패 값에 표시할 문구를 연결한다 */
} /* 복구 훈련의 처리 범위를 닫는다 */

function faultEvidence(drill: Drill) { /* 훈련을 받아 복구 훈련의 faultEvidence 작업을 처리한다 */
  return { /* 복구 훈련 처리 결과를 호출부에 반환한다 */
    drill_requested_at: drill.created_at, /* 훈련 요청 시각 항목에 대응하는 값을 지정한다 */
    service_stop_confirmed: Array.isArray(drill.samples) && drill.samples.some(sample => sample.at === drill.incident_at && sample.service === false), /* service_stop_confirmed 항목에 대응하는 값을 지정한다 */
  } /* faultEvidence의 처리 범위를 닫는다 */
} /* faultEvidence의 처리 범위를 닫는다 */

function unlinkedFault(drill: Drill): RecoveryRun { /* 훈련을 받아 복구 훈련의 unlinkedFault 작업을 처리한다 */
  const recovered = drill.status === 'external' /* recovered 값을 결정할 조건을 비교한다 */
  return { /* 복구 훈련 처리 결과를 호출부에 반환한다 */
    run_id: drill.run_id, created_at: drill.incident_at!, updated_at: drill.updated_at, vpc: drill.vpc, /* 실행 ID 항목에 대응하는 값을 지정한다 */
    role: drill.role, instance_id: drill.instance_id, status: recovered ? 'succeeded' : 'running', /* 역할 항목에 대응하는 값을 지정한다 */
    code: recovered ? 'external_recovery' : 'service_down', /* 코드 항목에 대응하는 값을 지정한다 */
    action: drill.role === 'web' ? 'restart_nginx' : drill.role === 'api' ? 'restart_fastapi' : 'start_patroni', /* 작업 항목에 대응하는 값을 지정한다 */
    evidence: { server_name: drill.name, incident_at: drill.incident_at, origin: 'simulation', drill_id: drill.run_id, ...faultEvidence(drill) }, /* 판정 근거 항목에 대응하는 값을 지정한다 */
  } /* unlinkedFault의 처리 범위를 닫는다 */
} /* unlinkedFault의 처리 범위를 닫는다 */

export function recoveryHistoryRuns(runs: RecoveryRun[], items: Drill[], vpc: string): RecoveryRun[] { /* 실행 목록, 항목 목록을 받아 복구 훈련의 recoveryHistoryRuns 작업을 처리한다 */
  const faults = items.filter(drill => drill.kind === 'fault' && drill.vpc === vpc && drill.incident_at) /* faults 조건에 맞는 항목만 남긴다 */
  const linked = new Set<string>() /* linked 항목의 중복을 없앤다 */
  const history = runs.filter(r => r.vpc === vpc).map(run => { /* 이력 조건에 맞는 항목만 남긴다 */
    const evidence = run.evidence /* 복구 훈련의 판정 근거를 정한다 */
    if (run.action === 'start_ec2' || evidence?.origin !== 'simulation' || !evidence.drill_id) return run /* run.action 조건에 해당하면 여기서 결과를 반환한다 */
    const drill = faults.find(item => item.run_id === evidence.drill_id && item.role === run.role /* 훈련 조건을 만족하는 항목을 찾는다 */
      && item.instance_id === run.instance_id && item.incident_at === evidence.incident_at /* item.instance_id 조건도 함께 만족해야 한다 */
      && (!item.recovery_id || item.recovery_id === run.run_id)) /* item.recovery_id 조건도 함께 만족해야 한다 */
    if (!drill) return run /* 훈련 조건에 해당하면 여기서 결과를 반환한다 */
    linked.add(drill.run_id) /* linked에 항목을 추가한다 */
    // Older runners did not save the request and stop sample with the recovery.
    return { ...run, evidence: { ...faultEvidence(drill), ...evidence } } /* 복구 훈련 처리 결과를 호출부에 반환한다 */
  }) /* recoveryHistoryRuns의 처리 범위를 닫는다 */
  for (const drill of faults) { /* 복구 훈련에서 훈련을 하나씩 처리한다 */
    if (!drill.recovery_id && !linked.has(drill.run_id) && (drill.status === 'waiting' || drill.status === 'external')) { /* drill.recovery_id 값이 비교 기준과 일치하는지 확인한다 */
      history.push(unlinkedFault(drill)) /* 이력에 항목을 추가한다 */
    } /* recoveryHistoryRuns의 처리 범위를 닫는다 */
  } /* recoveryHistoryRuns의 처리 범위를 닫는다 */
  return history.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at)) /* sort 호출 결과를 반환한다 */
} /* recoveryHistoryRuns의 처리 범위를 닫는다 */

export function loadReport(drill: Drill, stack: string) { /* 복구 훈련에서 보고서를 불러온다 */
  const end = !activeDrill(drill) /* 복구 훈련의 종료를 정한다 */
  const { cpu, memory, seconds: planned } = drill.settings /* 복구 훈련의 CPU를 정한다 */
  const last = drill.samples.at(-1) /* at 호출 결과를 마지막 값으로 사용한다 */
  const measured = drill.samples.length ? seconds(drill.samples[0].at, last!.at) : null /* 조건에 맞춰 measured를 선택한다 */
  const duration = end ? (seconds(drill.created_at, drill.updated_at) ?? '—') + '초' : '진행 중' /* 조건에 맞춰 경과 시간을 선택한다 */
  const normalized = ['completed', 'safety', 'stopped'].includes(drill.status) && last?.phase === 'stopped' /* normalized 값을 결정할 조건을 비교한다 */
  const details: [string, string | number][] = [ /* 복구 훈련의 상세 내역을 정한다 */
    ['작업', kinds[drill.kind]], ['실행 방식', '점검 모드'], ['서버 이름', drill.name], ['대상 EC2', drill.instance_id], /* ‘작업’ 문구를 복구 훈련에 포함한다 */
    ['스택', stack], ['VPC', drill.vpc], ['상태', drillState(drill)], ['작업 결과', drill.code], /* ‘스택’ 문구를 복구 훈련에 포함한다 */
    ['점검 ID', drill.run_id], ['접수 (KST)', atKst(drill.created_at)], ['마지막 갱신 (KST)', atKst(drill.updated_at)], /* ‘점검’ 문구를 복구 훈련에 포함한다 */
    ['CPU 목표 (%)', cpu || '—'], ['메모리 목표 (%)', memory || '—'], ['설정 시간 (초)', planned], /* ‘목표’ 문구를 복구 훈련에 포함한다 */
    ['최고 CPU (%)', drill.samples.length ? Math.max(...drill.samples.map(sample => sample.cpu)) : '—'], /* 복구 훈련에서 사용할 콜백의 입력과 동작을 지정한다 */
    ['최고 메모리 (%)', drill.samples.length ? Math.max(...drill.samples.map(sample => sample.memory)) : '—'], /* 복구 훈련에서 사용할 콜백의 입력과 동작을 지정한다 */
    ['관측 구간 (초)', measured ?? '—'], ['자원 정상화', normalized ? '확인' : '미확인'], /* ‘관측 구간’ 문구를 복구 훈련에 포함한다 */
    ['이상 관측 (KST)', atKst(drill.incident_at)], ['연결된 복구 ID', drill.recovery_id ?? '—'], /* ‘이상 관측’ 문구를 복구 훈련에 포함한다 */
  ] /* loadReport의 값 구성을 마친다 */
  const headers = ['관측 시각 (KST)', '단계', 'CPU (%)', '메모리 (%)', '서비스', drill.role.startsWith('db') ? 'Writer' : 'ALB'] /* 조건에 맞춰 헤더를 선택한다 */
  const rows = drill.samples.map(sample => [atKst(sample.at), phases[sample.phase] ?? sample.phase, sample.cpu, sample.memory, /* 각 항목을 변환해 조회한 행을 만든다 */
    sampleHealth(sample.service), sampleHealth(sample.alb)]) /* 복구 훈련에서 sampleHealth을 호출한다 */
  return { maintenance: true, name: drill.name, details, headers, rows, duration, elapsed: normalized ? '확인' : '미확인', /* 복구 훈련 처리 결과를 호출부에 반환한다 */
    observedLabel: '자원 정상화', note: '사용률은 서버 전체 측정값입니다. 관측 구간에는 종료 후 확인 시간도 포함됩니다.' } /* 관측 라벨 값에 표시할 문구를 연결한다 */
} /* loadReport의 처리 범위를 닫는다 */
