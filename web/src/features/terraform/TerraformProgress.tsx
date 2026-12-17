import { usePageVisible } from '../../observations/visibility' /* 인프라 진행률에 필요한 visibility 모듈을 불러온다 */
import { managementFetch } from '../../api/client.ts' /* 인프라 진행률에 필요한 client.ts 모듈을 불러온다 */
import { CircleSlash, Clock3, Cloud, Command, Layers, Network, Route, Server, Unplug } from 'lucide-react' /* 인프라 진행률에 쓸 아이콘을 선택한다 */
import { useEffect, useRef, useState } from 'react' /* 인프라 진행률에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { ResourceMark } from '../../components/visuals' /* 인프라 진행률에 필요한 visuals 모듈을 불러온다 */
import type { ResourceStatus } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */
import type { AwsInventory } from '../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import { executionErrors } from './TerraformActions' /* 인프라 진행률에 필요한 TerraformActions 모듈을 불러온다 */
import { applyProgress, sameCompletedRun, terraformFinishedAt, terraformOperation, terraformRunActive, terraformVerificationWindow, topologyForRun } from './terraformProgressState' /* 인프라 진행률에 필요한 terraformProgressState 모듈을 불러온다 */
import { destroyBackup } from './destroyBackup' /* 인프라 진행률에 필요한 destroyBackup 모듈을 불러온다 */
import type { ExpectedTopology, PhaseState, TerraformProgressState, TerraformRun } from './terraformProgressState' /* terraformProgressState에서 타입 정보만 가져온다 */
import { formatDateTimeWithSeconds, formatTime } from '../../utils/time' /* 인프라 진행률에 필요한 time 모듈을 불러온다 */

const stages = [ /* 인프라 진행률의 stages을 정한다 */
  { id: 'vpc', title: 'VPC와 네트워크', active: 'VPC 생성 중', Icon: Cloud }, /* ‘와 네트워크’ 문구를 인프라 진행률에 포함한다 */
  { id: 'subnet', title: '서브넷과 라우팅', active: '서브넷 연결 중', Icon: Layers }, /* ‘서브넷과 라우팅’ 문구를 인프라 진행률에 포함한다 */
  { id: 'nat', title: 'NAT 게이트웨이', active: 'NAT 생성 중', Icon: Route }, /* ‘게이트웨이’ 문구를 인프라 진행률에 포함한다 */
  { id: 'ec2', title: 'EC2 인스턴스', active: 'EC2 시작 중', Icon: Server }, /* ‘인스턴스’ 문구를 인프라 진행률에 포함한다 */
  { id: 'alb', title: 'ALB와 대상 그룹', active: 'ALB 연결 중', Icon: Network }, /* ‘와 대상 그룹’ 문구를 인프라 진행률에 포함한다 */
] as const /* const을 인프라 진행률 처리에 사용한다 */

export function useTerraformVerificationDeadline(run?: TerraformRun) { /* 인프라 진행률에서 Terraform 검증 마감 시각을 관리한다 */
  const deadline = run?.status === 'succeeded' ? terraformFinishedAt(run) + terraformVerificationWindow : NaN /* 마감 시각 값을 결정할 조건을 비교한다 */
  const [, markElapsed] = useState<number>() /* 를 화면 상태로 두고 갱신 함수를 받는다 */
  useEffect(() => { /* 인프라 진행률 상태와 외부 동작을 동기화한다 */
    const remaining = deadline - Date.now() /* 현재 시점을 remaining 값으로 기록한다 */
    if (!Number.isFinite(remaining) || remaining <= 0) return /* Number.isFinite 조건이 성립하지 않는 경우를 처리한다 */
    const timer = window.setTimeout(() => markElapsed(deadline), remaining) /* 타이머 타이머로 다음 처리를 예약한다 */
    return () => window.clearTimeout(timer) /* 기존 인프라 진행률 예약을 취소해 중복 실행을 막는다 */
  }, [deadline]) /* 인프라 진행률에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
} /* useTerraformVerificationDeadline의 처리 범위를 닫는다 */

export function useExpectedTopology(stackId: string | undefined, active: boolean, run?: TerraformRun, refresh = 0, vpcId?: string) { /* 인프라 진행률에서 expected_topology를 관리한다 */
  const pendingApply = run?.status === 'succeeded' && terraformOperation(run) === 'apply' ? run : undefined /* pendingApply 값을 결정할 조건을 비교한다 */
  const observation = pendingApply?.run_id /* 인프라 진행률의 관측을 정한다 */
  const appliedRevision = pendingApply?.result_revision ?? pendingApply?.revision /* 인프라 진행률의 appliedRevision을 정한다 */
  const visible = usePageVisible() /* 인프라 진행률에서 표시 여부를 관리할 훅을 호출한다 */
  const retryOnMissing = Boolean(observation || (!run && vpcId)) /* retryOnMissing 값을 결정할 조건을 비교한다 */
  const [record, setRecord] = useState<{ stackId: string; vpcId?: string; topology?: ExpectedTopology; observation?: string; error?: boolean }>() /* 기록을 화면 상태로 두고 갱신 함수를 받는다 */
  useEffect(() => { /* 인프라 진행률 상태와 외부 동작을 동기화한다 */
    if (!active || !visible || !stackId) return /* 인프라 진행률의 스택 식별자 조건을 검사한다 */
    const scope = { stackId, vpcId, observation } /* 인프라 진행률의 범위를 정한다 */
    const controller = new AbortController() /* 인프라 진행률 요청을 취소할 제어 객체를 만든다 */
    let timer: number | undefined /* let을 useExpectedTopology 처리에 사용한다 */
    async function load() { /* 인프라 진행률에서 load 작업을 처리한다 */
      try { /* 인프라 진행률 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const response = await managementFetch('/api/stacks/' + encodeURIComponent(scope.stackId) + '/expected-topology', { /* 비동기 작업을 마친 뒤 응답을 받는다 */
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]), /* 신호 항목에 대응하는 값을 지정한다 */
        }) /* load의 처리 범위를 닫는다 */
        if (!response.ok) throw new Error('Terraform 기대 구성 조회 실패') /* HTTP 응답이 성공 범위인지 확인한다 */
        const value = await response.json() /* 비동기 작업을 마친 뒤 값을 받는다 */
        if (value?.stack_id === stackId && Array.isArray(value.resources) && (!pendingApply || topologyForRun(value, pendingApply))) { /* 인프라 진행률의 스택 식별자 조건을 검사한다 */
          if (!controller.signal.aborted) setRecord({ ...scope, topology: value }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          return /* 인프라 진행률 처리를 여기서 끝낸다 */
        } /* load의 처리 범위를 닫는다 */
        if (!controller.signal.aborted) setRecord(scope) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } catch { /* 인프라 진행률에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!controller.signal.aborted) setRecord({ ...scope, error: true }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } /* load의 처리 범위를 닫는다 */
      if (retryOnMissing && !controller.signal.aborted) timer = window.setTimeout(load, 5_000) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    } /* load의 처리 범위를 닫는다 */
    void load() /* 인프라 진행률 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
    return () => { controller.abort(); window.clearTimeout(timer) } /* 기존 인프라 진행률 예약을 취소해 중복 실행을 막는다 */
    // A refresh of the same run does not restart an in-flight request.
  }, [active, visible, stackId, vpcId, observation, appliedRevision, retryOnMissing, refresh]) // eslint-disable-line react-hooks/exhaustive-deps /* 인프라 진행률에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  return record?.stackId === stackId && record?.vpcId === vpcId && record?.observation === observation /* 인프라 진행률의 조건 충족 여부를 반환한다 */
    ? { topology: record?.topology, error: record?.error } : {} /* 인프라 진행률 조건이 참일 때 사용할 값을 정한다 */
} /* useExpectedTopology의 처리 범위를 닫는다 */

export function useTerraformRun(stackId: string | undefined, active: boolean, refresh = 0, followRunId?: string) { /* 인프라 진행률에서 Terraform 실행을 관리한다 */
  const visible = usePageVisible() /* 인프라 진행률에서 표시 여부를 관리할 훅을 호출한다 */
  const [loadedStack, setLoadedStack] = useState<string>() /* loadedStack을 화면 상태로 두고 갱신 함수를 받는다 */
  const [result, setResult] = useState<{ run?: TerraformRun; error?: boolean }>({}) /* 결과를 화면 상태로 두고 갱신 함수를 받는다 */
  const [requestedRun, setRequestedRun] = useState<string>() /* 요청 실행을 화면 상태로 두고 갱신 함수를 받는다 */
  const trackedRun = useRef<string | undefined>(undefined) /* 렌더링 사이에 trackedRun을 보관할 참조를 만든다 */
  useEffect(() => { /* 인프라 진행률 상태와 외부 동작을 동기화한다 */
    if (!stackId || !active || !visible) return /* 인프라 진행률의 스택 식별자 조건을 검사한다 */
    let completed: TerraformRun | undefined /* let을 useTerraformRun 처리에 사용한다 */
    const controller = new AbortController() /* 인프라 진행률 요청을 취소할 제어 객체를 만든다 */
    const root = '/api/stacks/' + encodeURIComponent(stackId) + '/terraform/runs' /* 루트를 현재 값에 맞춰 구성한다 */
    const preferredRun = requestedRun ?? new URLSearchParams(window.location.search).get('run_id') /* 실행 ID 항목을 읽어 preferredRun 값으로 사용한다 */
    let timer: number | undefined /* let을 useTerraformRun 처리에 사용한다 */
    async function load() { /* 인프라 진행률에서 load 작업을 처리한다 */
      let summary: TerraformRun | undefined /* let을 load 처리에 사용한다 */
      try { /* 인프라 진행률 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]) /* any 호출 결과를 신호 값으로 사용한다 */
        if (followRunId) { /* followRunId 조건에 따라 인프라 진행률 처리를 나눈다 */
          const detail = await managementFetch(root + '/' + encodeURIComponent(followRunId), { signal }) /* 비동기 작업을 마친 뒤 상세 정보를 받는다 */
          if (detail.ok) { /* HTTP 응답이 성공 범위인지 확인한다 */
            const body = await detail.json() /* 비동기 작업을 마친 뒤 본문을 받는다 */
            const run: TerraformRun = body?.run ?? body /* 인프라 진행률의 실행을 정한다 */
            if (run?.run_id !== followRunId || run?.stack_id !== stackId || !Array.isArray(run.events)) throw new Error('Terraform 단계 응답 오류') /* 인프라 진행률의 스택 식별자 조건을 검사한다 */
            if (!controller.signal.aborted && trackedRun.current === requestedRun) setResult({ run }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
            if (terraformRunActive(run) && !controller.signal.aborted) timer = window.setTimeout(load, 5000) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
            return /* 인프라 진행률 처리를 여기서 끝낸다 */
          } /* load의 처리 범위를 닫는다 */
          if (detail.status !== 404 && detail.status !== 405) throw new Error('Terraform 단계 조회 실패') /* detail.status 값이 비교 기준과 일치하는지 확인한다 */
        } /* load의 처리 범위를 닫는다 */
        // The API puts queued/running work first. Keep full lookup for explicit run links.
        const path = await managementFetch(preferredRun ? root : root + '?limit=1', { signal }) /* 비동기 작업을 마친 뒤 경로를 받는다 */
        if (path.status === 404 || path.status === 405) { /* path.status 값이 비교 기준과 일치하는지 확인한다 */
          if (followRunId) throw new Error('Terraform 실행 조회 실패') /* followRunId 조건에 따라 인프라 진행률 처리를 나눈다 */
          if (!controller.signal.aborted && trackedRun.current === requestedRun) setResult({}) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          return /* 인프라 진행률 처리를 여기서 끝낸다 */
        } /* load의 처리 범위를 닫는다 */
        if (!path.ok) throw new Error('Terraform 실행 조회 실패') /* HTTP 응답이 성공 범위인지 확인한다 */
        const payload = await path.json() /* 비동기 작업을 마친 뒤 전송 데이터를 받는다 */
        if (!Array.isArray(payload?.runs)) throw new Error('Terraform 실행 응답 오류') /* Array.isArray 조건이 성립하지 않는 경우를 처리한다 */
        const scoped = (payload.runs as TerraformRun[]).filter((item) => item.stack_id === stackId) /* scoped 조건에 맞는 항목만 남긴다 */
        const preferred = scoped.find((item) => item.run_id === preferredRun) /* preferred 조건을 만족하는 항목을 찾는다 */
        const latest = scoped[0] /* 지정한 위치에서 최근을 읽는다 */
        summary = followRunId ? scoped.find((item) => item.run_id === followRunId) /* 요약 조건을 만족하는 항목을 찾는다 */
          : scoped.find(terraformRunActive) /* 인프라 진행률 조건이 거짓일 때 사용할 값을 정한다 */
            ?? (preferred && latest && Date.parse(preferred.updated_at) >= Date.parse(latest.updated_at) ? preferred : latest) /* 인프라 진행률 조건이 참일 때 사용할 값을 정한다 */
        if (followRunId && !summary) throw new Error('Terraform 실행을 아직 확인하지 못했습니다.') /* followRunId 조건에 따라 인프라 진행률 처리를 나눈다 */
        let run = summary /* 인프라 진행률의 실행을 정한다 */
        if (completed && summary && !summary.events && sameCompletedRun(summary, completed)) { /* 완료 조건에 따라 인프라 진행률 처리를 나눈다 */
          run = completed /* 인프라 진행률의 실행을 정한다 */
        } else if (summary && !summary.events) { /* 요약 조건에 따라 인프라 진행률 처리를 나눈다 */
          const detail = await managementFetch(root + '/' + encodeURIComponent(summary.run_id), { signal }) /* 비동기 작업을 마친 뒤 상세 정보를 받는다 */
          if (!detail.ok) throw new Error('Terraform 단계 조회 실패') /* HTTP 응답이 성공 범위인지 확인한다 */
          const body = await detail.json() /* 비동기 작업을 마친 뒤 본문을 받는다 */
          const next = body?.run ?? body /* 인프라 진행률의 다음을 정한다 */
          if (next?.run_id !== summary.run_id || next?.stack_id !== stackId || !Array.isArray(next?.events)) throw new Error('Terraform 단계 응답 오류') /* 인프라 진행률의 스택 식별자 조건을 검사한다 */
          run = next /* 인프라 진행률의 실행을 정한다 */
        } /* load의 처리 범위를 닫는다 */
        completed = run && !terraformRunActive(run) ? run : undefined /* 완료 값을 결정할 조건을 비교한다 */
        if (!controller.signal.aborted && trackedRun.current === requestedRun) setResult({ run }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } catch { /* 인프라 진행률에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!controller.signal.aborted && trackedRun.current === requestedRun) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          setResult((previous) => ({ run: summary ?? previous.run, error: true })) /* 결과를 새 상태로 갱신한다 */
        } /* load의 처리 범위를 닫는다 */
      } finally { /* 인프라 진행률 성공 여부와 관계없이 마무리한다 */
        if (!controller.signal.aborted && trackedRun.current === requestedRun) setLoadedStack(stackId) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } /* load의 처리 범위를 닫는다 */
      if (!controller.signal.aborted) timer = window.setTimeout(load, 5000) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    } /* load의 처리 범위를 닫는다 */
    void load() /* 인프라 진행률 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
    return () => { controller.abort(); window.clearTimeout(timer) } /* 기존 인프라 진행률 예약을 취소해 중복 실행을 막는다 */
  }, [active, visible, requestedRun, stackId, refresh, followRunId]) /* 인프라 진행률에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  return { ...result, loaded: loadedStack === stackId, track: (run: TerraformRun) => { /* 인프라 진행률의 조건 충족 여부를 반환한다 */
    if (run.stack_id !== stackId) return /* 인프라 진행률의 스택 식별자 조건을 검사한다 */
    trackedRun.current = run.run_id /* 인프라 진행률의 trackedRun.current을 정한다 */
    setResult({ run }) /* 결과를 새 상태로 갱신한다 */
    setRequestedRun(run.run_id) /* 요청 실행을 새 상태로 갱신한다 */
  } } /* useTerraformRun의 처리 범위를 닫는다 */
} /* useTerraformRun의 처리 범위를 닫는다 */

export const demoStageCount = stages.length /* 항목 수를 읽어 demoStageCount 계산에 쓴다 */

const marks: Record<PhaseState, ResourceStatus> = { /* 인프라 진행률의 marks을 정한다 */
  ready: { tone: 'good', label: '구성 확인' }, /* 준비 여부 값에 표시할 문구를 연결한다 */
  checking: { tone: 'blue', label: '확인 중' }, /* checking 값에 표시할 문구를 연결한다 */
  failed: { tone: 'bad', label: '실행 실패' }, /* 실패 값에 표시할 문구를 연결한다 */
  waiting: { tone: 'muted', label: '확인 대기' }, /* waiting 값에 표시할 문구를 연결한다 */
  skipped: { tone: 'muted', label: '구성 대상 아님', icon: CircleSlash }, /* skipped 값에 표시할 문구를 연결한다 */
} /* 인프라 진행률의 처리 범위를 닫는다 */

const runMarks: Record<TerraformRun['status'], ResourceStatus> = { /* 인프라 진행률의 runMarks을 정한다 */
  queued: { label: '실행 대기', tone: 'muted', icon: Clock3 }, /* 대기 값에 표시할 문구를 연결한다 */
  running: { label: '실행 중', tone: 'blue' }, /* 실행 중인 값에 표시할 문구를 연결한다 */
  succeeded: { label: '완료', tone: 'good' }, /* succeeded 값에 표시할 문구를 연결한다 */
  failed: { label: '실패', tone: 'bad' }, /* 실패 값에 표시할 문구를 연결한다 */
  canceled: { label: '취소', tone: 'muted', icon: CircleSlash }, /* canceled 값에 표시할 문구를 연결한다 */
  cancelled: { label: '취소', tone: 'muted', icon: CircleSlash }, /* cancelled 값에 표시할 문구를 연결한다 */
} /* 인프라 진행률의 처리 범위를 닫는다 */
const stepLabels: Record<string, string> = { preflight: '실행 대상 확인 중', plan: 'Terraform 계획 확인 중', /* 인프라 진행률의 단계 라벨 목록을 정한다 */
  verify_plan: '저장된 계획 재검증 중', apply: 'Terraform 구성 실행 중', destroy: 'Terraform 삭제 실행 중', /* verify_plan 값에 표시할 문구를 연결한다 */
  backup_database: 'DB 백업 중' } /* 백업 데이터베이스 항목에 대응하는 값을 지정한다 */

export function terraformProgressStatus(progress: TerraformProgressState, run: TerraformRun | undefined, { planning, requesting, disconnected }: { /* 진행률, 실행을 받아 인프라 진행률의 terraformProgressStatus 작업을 처리한다 */
  planning: boolean; requesting: boolean; disconnected?: boolean /* planning 항목에 대응하는 값을 지정한다 */
}): ResourceStatus | undefined { /* terraformProgressStatus의 처리 단계를 마친다 */
  if (requesting) return { label: '인프라 구성 요청 중', tone: 'blue' } /* requesting 조건에 해당하면 여기서 결과를 반환한다 */
  if (planning) return { label: 'Terraform 계획 확인 중', tone: 'blue' } /* planning 조건에 해당하면 여기서 결과를 반환한다 */
  if (disconnected) return { label: '실행 기록 연결 끊김', tone: 'bad', icon: Unplug } /* disconnected 조건에 해당하면 여기서 결과를 반환한다 */
  if (progress.verification === 'confirmed') return { label: '인프라 구성 완료', tone: 'good' } /* progress.verification 조건에 해당하면 여기서 결과를 반환한다 */
  if (progress.verification === 'waiting') return { label: 'AWS 리소스 확인 중', tone: 'blue' } /* progress.verification 조건에 해당하면 여기서 결과를 반환한다 */
  if (progress.verification === 'delayed') return { label: 'AWS 리소스 확인 지연', tone: 'muted', icon: Clock3 } /* progress.verification 조건에 해당하면 여기서 결과를 반환한다 */
  if (progress.verification === 'unavailable') return { label: 'AWS 리소스 확인 불가', tone: 'muted', icon: Unplug } /* progress.verification 조건에 해당하면 여기서 결과를 반환한다 */
  if (!run) return undefined /* 실행 값이 있는지 확인한다 */
  if (run.status === 'succeeded' && progress.operation === 'destroy') return { label: 'Terraform 삭제 실행 완료', tone: 'good' } /* run.status 조건에 해당하면 여기서 결과를 반환한다 */
  const label = progress.operation === 'destroy' ? '인프라 삭제' : progress.operation === 'apply' ? '인프라 구성' : 'Terraform 실행' /* 라벨 값을 결정할 조건을 비교한다 */
  const step = run.status === 'running' && stepLabels[run.events?.at(-1)?.step ?? ''] /* 단계 값을 결정할 조건을 비교한다 */
  return { ...runMarks[run.status], label: step || label + ' ' + runMarks[run.status].label } /* 인프라 진행률 처리 결과를 호출부에 반환한다 */
} /* terraformProgressStatus의 처리 범위를 닫는다 */

export function TerraformProgress({ inventory, run, progress = applyProgress({ inventory }), status, working, albObservationError, showStages = true, demoStage, onDemoStart, controls, actions }: { /* 인프라 진행률의 TerraformProgress을 화면에 구성한다 */
  inventory?: AwsInventory; run?: TerraformRun; progress?: TerraformProgressState; status?: ResourceStatus; working?: boolean /* 인벤토리 항목에 대응하는 값을 지정한다 */
  albObservationError?: boolean; showStages?: boolean; demoStage?: number | null; onDemoStart?: () => void; controls?: ReactNode; actions?: ReactNode /* ALB 관측 오류 항목에 대응하는 값을 지정한다 */
}) { /* TerraformProgress의 처리 단계를 마친다 */
  const phase = demoStage == null ? stages.map(({ id }) => progress.phases.get(id) ?? 'waiting') /* waiting 항목을 읽어 단계 값으로 사용한다 */
    : stages.map((_, index): PhaseState => index < demoStage ? 'ready' : index === demoStage ? 'checking' : 'waiting') /* 인프라 진행률 조건이 거짓일 때 사용할 값을 정한다 */
  const finished = phase.filter((state) => state === 'ready').length /* 종료 조건에 맞는 항목만 남긴다 */
  const applicable = phase.filter((state) => state !== 'skipped').length /* applicable 조건에 맞는 항목만 남긴다 */
  const demo = demoStage !== undefined /* 모의 장애 값을 결정할 조건을 비교한다 */
  const progressing = demo ? demoStage !== null : Boolean(run || inventory?.vpc || working) /* progressing 값을 결정할 조건을 비교한다 */
  const activeStep = demoStage != null ? stages[demoStage]?.active : undefined /* 활성 단계 값을 결정할 조건을 비교한다 */
  const lastEvent = run?.events?.at(-1) /* 인프라 진행률의 마지막 이벤트를 정한다 */
  const runError = !working && run?.status === 'failed' && lastEvent?.evidence ? executionErrors[lastEvent.evidence] : undefined /* 실행 오류 값을 결정할 조건을 비교한다 */
  const backupRetained = run?.status === 'succeeded' && progress.operation === 'destroy' && run.events?.some((event) => /* backupRetained 조건을 만족하는 항목을 찾는다 */
    event.step === 'retain_backup' && event.status === 'succeeded' && event.evidence === 'backup_bucket_retained' && event.aws_id) /* 인프라 진행률 값과 기대값을 비교한다 */
  const backup = destroyBackup(run) /* destroyBackup 호출 결과를 백업 값으로 사용한다 */
  const summary: ResourceStatus | undefined = status ?? (demoStage === demoStageCount ? { label: '모의 배포 완료', tone: 'good' } /* 요약 값을 결정할 조건을 비교한다 */
    : activeStep ? { label: activeStep, tone: 'blue' } : undefined) /* 인프라 진행률 조건이 거짓일 때 사용할 값을 정한다 */

  return <section className="card panel console-terraform" aria-labelledby="terraform-title">{/* 인프라 진행률 구역을 배치한다 */}
    <header>{/* 인프라 진행률 머리글을 배치한다 */}
      <span className="console-setup-icon"><Cloud size={23} aria-hidden="true" /></span>{/* 인프라 진행률의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      <div><h2 id="terraform-title">{actions ? 'Terraform 인프라' : 'AWS 인프라 배포'}</h2>{/* 인프라 진행률 영역을 배치한다 */}
        {inventory && <p>{inventory.project} · {inventory.region}</p>}</div>{/* 표시 조건에 맞는 인프라 진행률 내용만 렌더링한다 */}
      {demo && <span className="app-environment is-demo">모의 배포</span>}{/* 표시 조건에 맞는 인프라 진행률 내용만 렌더링한다 */}
      {(actions || summary) && <div className="console-terraform-summary">{summary && <ResourceMark status={summary} />}</div>}{/* 표시 조건에 맞는 인프라 진행률 내용만 렌더링한다 */}
      {controls}{/* controls을 화면에 표시한다 */}
    </header>{/* 인프라 진행률 머리글을 닫는다 */}
    <div className="console-terraform-body">{/* 인프라 진행률 영역을 배치한다 */}
      <span className="visually-hidden" role="status">{summary?.label}</span>{/* 요약을 문구에 표시한다 */}
      {actions}{/* 작업 목록을 화면에 표시한다 */}
      {demo && <span className="console-command"><Command size={16} aria-hidden="true" /><code>terraform apply -auto-approve</code></span>}{/* 표시 조건에 맞는 인프라 진행률 내용만 렌더링한다 */}
      {backup && <p className="subtle">삭제 전 DB 백업 · {backup.status === 'running' ? '진행 중' /* 표시 조건에 맞는 인프라 진행률 내용만 렌더링한다 */
        : backup.status === 'failed' ? '실패 · 삭제하지 않음' /* 인프라 진행률 조건이 거짓일 때 사용할 값을 정한다 */
        : backup.status === 'skipped' ? '건너뜀 · ' + backup.reason /* 인프라 진행률 조건이 거짓일 때 사용할 값을 정한다 */
        : <>{backup.atStop ? '중지 시점 백업 사용' : backup.previous ? '직전 삭제의 백업 사용' : '완료'} · <code>{backup.backupId}</code>{/* 인프라 진행률 조건이 거짓일 때 사용할 값을 정한다 */}
          {backup.checkedAt && <> · {formatDateTimeWithSeconds(new Date(backup.checkedAt))} 확인</>}</>}</p>}{/* 표시 조건에 맞는 인프라 진행률 내용만 렌더링한다 */}
      {backupRetained && <p className="subtle">DB 백업 보존</p>}{/* 표시 조건에 맞는 인프라 진행률 내용만 렌더링한다 */}
      {runError && <p role="alert">{runError}{/* 표시 조건에 맞는 인프라 진행률 내용만 렌더링한다 */}
        {lastEvent?.evidence === 'backup_bucket_not_empty' && lastEvent.aws_id && <> <code>{lastEvent.aws_id}</code></>}{/* 표시 조건에 맞는 인프라 진행률 내용만 렌더링한다 */}
      </p>}{/* 인프라 진행률 문단을 닫는다 */}
      {showStages && progressing && progress.operation !== 'destroy' ? <>{/* 표시 조건에 맞는 인프라 진행률 내용만 렌더링한다 */}
        <div className="console-progress-line">{/* 인프라 진행률 영역을 배치한다 */}
          <progress aria-label="인프라 배포 단계" aria-valuetext={`전체 ${applicable}단계 중 ${finished}단계 확인`} value={finished} max={applicable || stages.length} />{/* 인프라 진행률 progress을 배치한다 */}
          <span aria-hidden="true">{finished}/{applicable}</span>{/* 인프라 진행률의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        </div>{/* 인프라 진행률 영역을 닫는다 */}
        <ol className="console-terraform-steps">{/* 인프라 진행률 순서 목록을 배치한다 */}
          {stages.map(({ id, title, Icon }, index) => { /* stages을 순서대로 화면에 표시한다 */
            const state = phase[index] /* 지정한 위치에서 상태를 읽는다 */
            let mark = marks[state] /* 지정한 위치에서 mark을 읽는다 */
            if (!demo && id === 'alb' && albObservationError && (state === 'checking' || state === 'waiting')) { /* 모의 장애 값이 비교 기준과 일치하는지 확인한다 */
              mark = { label: 'ALB 구성 조회 불가', tone: 'muted', icon: Unplug } /* 인프라 진행률의 mark을 정한다 */
            } else if (!demo && !working && state === 'checking') { /* 모의 장애 값이 비교 기준과 일치하는지 확인한다 */
              mark = { label: '재확인 대기', tone: 'muted', icon: Clock3 } /* 인프라 진행률의 mark을 정한다 */
            } /* TerraformProgress의 처리 범위를 닫는다 */
            return <li key={id} data-stage={mark.tone}>{/* 인프라 진행률 목록 항목을 배치한다 */}
              <Icon size={17} aria-hidden="true" /><strong>{title}</strong><ResourceMark status={mark} />{/* 인프라 진행률의 장식 요소를 화면 읽기 순서에서 뺀다 */}
            </li> /* 인프라 진행률 목록 항목을 닫는다 */
          })}{/* TerraformProgress의 처리 범위를 닫는다 */}
        </ol>{/* 인프라 진행률 순서 목록을 닫는다 */}
      </> : null}{/* 인프라 진행률에서 여러 요소를 추가 태그 없이 묶는다 */}
      {run && <details className="detail-disclosure console-run-events" data-terraform-run-id={run.run_id}>{/* 표시 조건에 맞는 인프라 진행률 내용만 렌더링한다 */}
        <summary>실행 기록</summary>{/* ‘실행 기록’ 펼침 제목을 표시한다 */}
        <p><code>{run.run_id}</code> · <time dateTime={run.updated_at}>{formatTime(Date.parse(run.updated_at))} KST</time></p>{/* run.run_id를 문단에 표시한다 */}
        <ol>{[...run.events ?? []].sort((a, b) => b.seq - a.seq).slice(0, 12).map((event) => /* 인프라 진행률 순서 목록을 배치한다 */
          <li key={event.seq}><code>{event.resource_address ?? event.step}</code>{/* event.resource_address을 목록 항목에 표시한다 */}
            <span>{event.aws_id ?? event.evidence ?? ''}</span>{/* event.aws_id를 문구에 표시한다 */}
            {event.observed_at && <time dateTime={event.observed_at}>{formatTime(Date.parse(event.observed_at))}</time>}{/* 표시 조건에 맞는 인프라 진행률 내용만 렌더링한다 */}
          </li>)}</ol>{/* 인프라 진행률 목록 항목을 닫는다 */}
      </details>}{/* 인프라 진행률 상세 영역을 닫는다 */}
      {demo && demoStage === null && <button type="button" className="btn btn-solid ops-button" onClick={onDemoStart}>Terraform 배포 시작</button>}{/* 표시 조건에 맞는 인프라 진행률 내용만 렌더링한다 */}
    </div>{/* 인프라 진행률 영역을 닫는다 */}
  </section> /* 인프라 진행률 구역을 닫는다 */
} /* TerraformProgress의 처리 범위를 닫는다 */
