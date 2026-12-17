import { ApiError, jsonPost, requestJson } from '../../api/client.ts' /* 예시 서비스에 필요한 client.ts 모듈을 불러온다 */
import { useEffect, useEffectEvent, useId, useRef, useState } from 'react' /* 예시 서비스에 필요한 React 기능을 불러온다 */
import { Play, Square } from 'lucide-react' /* 예시 서비스에 쓸 아이콘을 선택한다 */
import { formatTime } from '../../utils/time' /* 예시 서비스에 필요한 time 모듈을 불러온다 */
import { ResourceMark } from '../../components/visuals' /* 예시 서비스에 필요한 visuals 모듈을 불러온다 */
import type { Tone } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */
import { LoadingRows } from '../../components/PanelLoading' /* 예시 서비스에 필요한 PanelLoading 모듈을 불러온다 */
import { OperationFeedback } from '../../components/OperationFeedback' /* 예시 서비스에 필요한 OperationFeedback 모듈을 불러온다 */
import { idleRefreshMs, startPolling } from '../../observations/polling' /* 예시 서비스에 필요한 polling 모듈을 불러온다 */
import { operationGuidance } from '../../operationGuidance' /* 예시 서비스에 필요한 operationGuidance 모듈을 불러온다 */
import type { OperationGuidance } from '../../operationGuidance' /* operationGuidance에서 타입 정보만 가져온다 */
import { serviceOutcome } from '../../shared/operationJobNotices' /* 예시 서비스에 필요한 operationJobNotices 모듈을 불러온다 */
import { useOperationToasts } from '../../shared/operationToasts' /* 예시 서비스에 필요한 operationToasts 모듈을 불러온다 */

import { AppDeliveryPanel, DeliveryPlaceholder } from './AppDeliveryPanel' /* 예시 서비스에 필요한 AppDeliveryPanel 모듈을 불러온다 */
import type { Delivery } from './appDelivery' /* appDelivery에서 타입 정보만 가져온다 */
import { DeploymentRuns, stageDetails } from './DeploymentRunDetails' /* 예시 서비스에 필요한 DeploymentRunDetails 모듈을 불러온다 */
import type { Action, Deployment } from './DeploymentRunDetails' /* DeploymentRunDetails에서 타입 정보만 가져온다 */
import type { DeploymentObservation } from '../monitoring/monitoringStatus' /* monitoringStatus에서 타입 정보만 가져온다 */

type Lifecycle = DeploymentObservation & { /* 예시 서비스에서 사용할 Lifecycle 타입을 정의한다 */
  code: string /* 코드 항목에 대응하는 값을 지정한다 */
  can_start: boolean; can_stop: boolean /* can_start 항목에 대응하는 값을 지정한다 */
  start_block_code?: string | null; stop_block_code?: string | null /* start_block_code 항목에 대응하는 값을 지정한다 */
} /* Lifecycle의 처리 범위를 닫는다 */
type DeploymentList = { delivery?: Delivery; stack_id: string; previous_count?: number; source_revision: string; runs: Deployment[]; lifecycle: Lifecycle } /* 예시 서비스에서 사용할 DeploymentList 타입을 정의한다 */
type SubmitRequest = { id: string; retry_of: string | null } /* 예시 서비스에서 사용할 SubmitRequest 타입을 정의한다 */

const lifecycleLabels: Record<string, string> = { /* 예시 서비스의 lifecycleLabels을 정한다 */
  updating: '앱 배포 중', absent: '가동 대상 없음', not_deployed: '가동 준비 완료', stopped: '중지 확인', running: '가동 중', /* updating 값에 표시할 문구를 연결한다 */
  partial: '일부 서비스만 가동', unknown: '배포 대상 확인 중', starting: '가동 실행 중', stopping: '중지 실행 중', /* partial 값에 표시할 문구를 연결한다 */
} /* 예시 서비스의 처리 범위를 닫는다 */
async function api<T>(path: string, signal: AbortSignal, body?: object, key?: string): Promise<T> { /* 경로, 신호를 받아 예시 서비스의 api 작업을 처리한다 */
  return requestJson<T>(path, 'Ansible 요청에 실패했습니다.', { /* 예시 서비스 처리 결과를 호출부에 반환한다 */
    signal, ...(body && jsonPost(body, key, { 'X-Albatross-Ansible': '1' })), /* 신호를 관련 항목에 포함한다 */
  }) /* api의 처리 범위를 닫는다 */
} /* api의 처리 범위를 닫는다 */

const actionLabels = { start: '서비스 가동', stop: '서비스 중지' } /* 예시 서비스의 작업 라벨 목록을 정한다 */
const activePollMs = 1_000 /* 예시 서비스의 activePollMs을 정한다 */

function isWorking(run?: Deployment) { /* 예시 서비스에서 working 조건을 확인한다 */
  return run?.status === 'queued' || run?.status === 'running' /* 예시 서비스의 조건 충족 여부를 반환한다 */
} /* isWorking의 처리 범위를 닫는다 */

function serviceReasonCode(code: string | null | undefined, action?: Action) { /* 코드, 작업을 받아 예시 서비스의 serviceReasonCode 작업을 처리한다 */
  return code === 'ec2_stopped' && action === 'stop' ? 'ec2_stopped_for_stop' : code /* 예시 서비스의 조건 충족 여부를 반환한다 */
} /* serviceReasonCode의 처리 범위를 닫는다 */

function serviceIssue(error: unknown, action?: Action): OperationGuidance { /* 오류, 작업을 받아 예시 서비스의 serviceIssue 작업을 처리한다 */
  const fallback = { reason: 'Ansible 실행기와 연결하지 못했습니다.', next: '관리 VM의 Ansible 실행기와 연결을 확인하세요.' } /* 예시 서비스의 fallback을 정한다 */
  return error instanceof ApiError /* 예시 서비스 처리 결과를 호출부에 반환한다 */
    ? operationGuidance(serviceReasonCode(error.reasonCode ?? error.code, action), error.message, error.status, fallback) : fallback /* 예시 서비스 조건이 참일 때 사용할 값을 정한다 */
} /* serviceIssue의 처리 범위를 닫는다 */

export function AnsibleDeployment({ stackId, vpcId, subtitle, refresh, active, prerequisite, checkingInventory, noVpc, observationOnly, terraformBusy, onBusyChange, onObservation, onViewRun }: { /* 예시 서비스의 AnsibleDeployment을 화면에 구성한다 */
  stackId?: string; vpcId?: string; subtitle?: string; refresh: number; active: boolean; prerequisite?: OperationGuidance; observationOnly: boolean; checkingInventory?: boolean; noVpc?: boolean /* 스택 ID 항목에 대응하는 값을 지정한다 */
  terraformBusy: boolean; onBusyChange: (busy: boolean) => void /* Terraform 작업 진행 여부 항목에 대응하는 값을 지정한다 */
  onObservation: (value: DeploymentObservation | undefined) => void; onViewRun: (runId: string) => void /* onObservation 호출에 필요한 인수를 정한다 */
}) { /* AnsibleDeployment의 처리 단계를 마친다 */
  const base = stackId && '/api/stacks/' + encodeURIComponent(stackId) + '/ansible/deployments' /* base 값을 결정할 조건을 비교한다 */
  const enabledScope = active && !prerequisite && Boolean(base) /* 사용 여부 범위 값을 결정할 조건을 비교한다 */
  const storage = 'albatross-ansible-release-deployment:' + stackId /* 예시 서비스의 저장소를 정한다 */
  const title = useId() /* 예시 서비스에서 제목을 관리할 훅을 호출한다 */
  const notify = useOperationToasts() /* 예시 서비스에서 notify를 관리할 훅을 호출한다 */
  const [ownedRun, setOwnedRun] = useState<string>() /* ownedRun을 화면 상태로 두고 갱신 함수를 받는다 */
  const pollEnabled = (active || Boolean(ownedRun)) && !prerequisite && Boolean(base) /* pollEnabled 값을 결정할 조건을 비교한다 */
  const submitRequest = useRef<AbortController | undefined>(undefined) /* 렌더링 사이에 submitRequest을 보관할 참조를 만든다 */
  const pending = useRef<Partial<Record<Action, SubmitRequest>>>({}) /* 렌더링 사이에 대기 중인을 보관할 참조를 만든다 */
  const responseVersion = useRef(0) /* 렌더링 사이에 응답 버전을 보관할 참조를 만든다 */
  const activeRun = useRef<string | undefined>(undefined) /* 렌더링 사이에 활성 실행을 보관할 참조를 만든다 */
  const refreshStatus = useRef<() => void>(() => {}) /* 렌더링 사이에 refreshStatus을 보관할 참조를 만든다 */
  const [delivery, setDelivery] = useState<Delivery>() /* delivery를 화면 상태로 두고 갱신 함수를 받는다 */
  const [release, setRelease] = useState<string>() /* 릴리스를 화면 상태로 두고 갱신 함수를 받는다 */
  const [runs, setRuns] = useState<Deployment[]>([]) /* 실행 목록을 화면 상태로 두고 갱신 함수를 받는다 */
  const [previousCount, setPreviousCount] = useState(0) /* 이전 개수를 화면 상태로 두고 갱신 함수를 받는다 */
  const [lifecycle, setLifecycle] = useState<Lifecycle>() /* lifecycle를 화면 상태로 두고 갱신 함수를 받는다 */
  const [feedbackAction, setFeedbackAction] = useState<Action>() /* feedbackAction을 화면 상태로 두고 갱신 함수를 받는다 */
  const [requestError, setRequestError] = useState<OperationGuidance>() /* 요청 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const [loadError, setLoadError] = useState<OperationGuidance>() /* loadError을 화면 상태로 두고 갱신 함수를 받는다 */
  const [submitting, setSubmitting] = useState(false) /* submitting을 화면 상태로 두고 갱신 함수를 받는다 */
  const finishOwned = useEffectEvent((ready: Deployment) => { /* 예시 서비스에서 finishOwned를 관리할 훅을 호출한다 */
    if (ready.run_id !== ownedRun || ready.stack_id !== stackId || (ready.vpc_id && ready.vpc_id !== vpcId)) return /* 예시 서비스의 VPC 식별자 조건을 검사한다 */
    const outcome = serviceOutcome(ready) /* serviceOutcome 호출 결과를 outcome 값으로 사용한다 */
    if (!outcome) return /* outcome 조건이 성립하지 않는 경우를 처리한다 */
    notify({ ...outcome, id: 'service:' + ready.run_id, subtitle, /* 예시 서비스에서 notify를 호출한다 */
      onDetails: outcome.status === 'error' ? () => onViewRun(ready.run_id) : undefined }) /* onDetails 항목에 대응하는 값을 지정한다 */
    if (!active) setRuns((previous) => previous.map((item) => item.run_id === ready.run_id ? ready : item)) /* 활성 값이 비교 기준과 일치하는지 확인한다 */
    setOwnedRun(undefined) /* OwnedRun을 새 상태로 갱신한다 */
  }) /* AnsibleDeployment의 처리 범위를 닫는다 */
  const run = runs[0] /* 지정한 위치에서 실행을 읽는다 */
  useEffect(() => () => submitRequest.current?.abort(), []) /* 예시 서비스 상태와 외부 동작을 동기화한다 */
  useEffect(() => { /* 예시 서비스 상태와 외부 동작을 동기화한다 */
    if (run) finishOwned(run) /* 실행 조건에 따라 예시 서비스 처리를 나눈다 */
  }, [ownedRun, run]) /* 예시 서비스에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  const working = isWorking(run) /* isWorking 호출 결과를 working 값으로 사용한다 */
  const ownBusy = submitting || working /* ownBusy 값을 결정할 조건을 비교한다 */
  const commonBlock = prerequisite ?? (!stackId ? operationGuidance('stack_unselected') /* 조건에 맞춰 commonBlock을 선택한다 */
    : !active ? operationGuidance('loading') /* 예시 서비스 조건이 거짓일 때 사용할 값을 정한다 */
    : submitting || submitRequest.current ? operationGuidance('submitting') /* 예시 서비스 조건이 거짓일 때 사용할 값을 정한다 */
    : working ? operationGuidance('deployment_busy') /* 예시 서비스 조건이 거짓일 때 사용할 값을 정한다 */
    : terraformBusy ? operationGuidance('state_busy') /* 예시 서비스 조건이 거짓일 때 사용할 값을 정한다 */
    : loadError ?? (!lifecycle ? operationGuidance('loading') : undefined)) /* 예시 서비스 조건이 거짓일 때 사용할 값을 정한다 */
  const startBlock = commonBlock ?? (lifecycle?.can_start !== true || !release /* startBlock 값을 결정할 조건을 비교한다 */
    ? operationGuidance(lifecycle?.start_block_code ?? (observationOnly ? 'stack_observation_only' : lifecycle?.code), /* 예시 서비스 조건이 참일 때 사용할 값을 정한다 */
      undefined, undefined, operationGuidance(release ? 'service_not_ready' : 'source_unavailable')) : undefined) /* undefined를 관련 항목에 포함한다 */
  const stopBlock = commonBlock ?? (lifecycle?.can_stop !== true /* stopBlock 값을 결정할 조건을 비교한다 */
    ? operationGuidance(serviceReasonCode(lifecycle?.stop_block_code ?? (observationOnly ? 'stack_observation_only' : lifecycle?.code), 'stop'), /* 예시 서비스 조건이 참일 때 사용할 값을 정한다 */
      undefined, undefined, operationGuidance('service_not_ready')) : undefined) /* undefined를 관련 항목에 포함한다 */

  useEffect(() => { /* 예시 서비스 상태와 외부 동작을 동기화한다 */
    onBusyChange(active && ownBusy) /* 예시 서비스에서 onBusyChange를 호출한다 */
    return () => onBusyChange(false) /* 예시 서비스 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
  }, [active, ownBusy, onBusyChange]) /* 예시 서비스에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const stoppingVpc = working && run?.action === 'stop' ? run.vpc_id : undefined /* stoppingVpc 값을 결정할 조건을 비교한다 */
  useEffect(() => { /* 예시 서비스 상태와 외부 동작을 동기화한다 */
    if (!enabledScope) { /* 사용 여부 범위 조건이 성립하지 않는 경우를 처리한다 */
      onObservation(undefined) /* 예시 서비스에서 onObservation을 호출한다 */
    } else if (stoppingVpc) { /* stoppingVpc 조건에 따라 예시 서비스 처리를 나눈다 */
      onObservation({ state: 'stopping', vpc_id: stoppingVpc, observed_at: null }) /* 예시 서비스에서 onObservation을 호출한다 */
    } else { /* 예시 서비스에서 앞 조건에 해당하지 않는 경우를 처리한다 */
      onObservation(!loadError && (!ownBusy || lifecycle?.state === 'stopped') ? lifecycle : undefined) /* 예시 서비스에서 onObservation을 호출한다 */
    } /* AnsibleDeployment의 처리 범위를 닫는다 */
  }, [enabledScope, lifecycle, loadError, onObservation, ownBusy, stoppingVpc]) /* 예시 서비스에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 예시 서비스 상태와 외부 동작을 동기화한다 */
    if (!pollEnabled || !base) { /* pollEnabled 조건이 성립하지 않는 경우를 처리한다 */
      setDelivery(undefined) /* Delivery를 새 상태로 갱신한다 */
      setLifecycle(undefined) /* Lifecycle를 새 상태로 갱신한다 */
      setLoadError(undefined) /* LoadError을 새 상태로 갱신한다 */
      return /* 예시 서비스 처리를 여기서 끝낸다 */
    } /* AnsibleDeployment의 처리 범위를 닫는다 */
    const endpoint = base /* 예시 서비스의 엔드포인트를 정한다 */
    let detailsAvailable = true /* 상세 내역 가용을 참으로 설정한다 */
    const poll = startPolling(async (signal) => { /* poll 값을 결정할 조건을 비교한다 */
      if (submitRequest.current) return idleRefreshMs /* submitRequest.current 조건에 해당하면 여기서 결과를 반환한다 */
      const version = responseVersion.current /* 예시 서비스의 버전을 정한다 */
      const requestSignal = AbortSignal.any([signal, AbortSignal.timeout(15_000)]) /* any 호출 결과를 요청 신호 값으로 사용한다 */
      const current = detailsAvailable ? activeRun.current : undefined /* 조건에 맞춰 현재를 선택한다 */
      const obsolete = () => signal.aborted || responseVersion.current !== version /* 예시 서비스에서 사용할 obsolete 함수를 정의한다 */
      try { /* 예시 서비스 작업 중 발생할 예외를 이 범위에서 처리한다 */
        if (current) { /* 현재 조건에 따라 예시 서비스 처리를 나눈다 */
          const deployment = await api<Deployment>(endpoint + '/' + encodeURIComponent(current), requestSignal) /* 비동기 작업을 마친 뒤 배포를 받는다 */
          if (obsolete()) return idleRefreshMs /* obsolete 조건에 해당하면 여기서 결과를 반환한다 */
          if (deployment.stack_id !== stackId || deployment.run_id !== current) throw new Error('Deployment scope changed') /* 예시 서비스의 스택 식별자 조건을 검사한다 */
          if (isWorking(deployment)) { /* isWorking 조건에 따라 예시 서비스 처리를 나눈다 */
            setRuns((previous) => previous.map((run) => run.run_id === current ? deployment : run)) /* 실행 목록을 새 상태로 갱신한다 */
            setLoadError(undefined) /* LoadError을 새 상태로 갱신한다 */
            return activePollMs /* activePollMs을 호출부에 반환한다 */
          } /* AnsibleDeployment의 처리 범위를 닫는다 */
          finishOwned(deployment) /* 예시 서비스에서 finishOwned를 호출한다 */
          // The history and the verified lifecycle need to advance together.
          activeRun.current = undefined /* activeRun.current 값이 아직 없음을 나타낸다 */
          return 0 /* 0를 호출부에 반환한다 */
        } /* AnsibleDeployment의 처리 범위를 닫는다 */
        const deployments = await api<DeploymentList>(endpoint + '?latest_only=true', requestSignal) /* 비동기 작업을 마친 뒤 배포 목록을 받는다 */
        if (obsolete()) return idleRefreshMs /* obsolete 조건에 해당하면 여기서 결과를 반환한다 */
        if (deployments.stack_id !== stackId || deployments.runs.some((item) => item.stack_id !== stackId)) { /* 예시 서비스의 스택 식별자 조건을 검사한다 */
          throw new Error('Deployment scope changed') /* 예시 서비스 오류를 호출한 곳에 전달한다 */
        } /* AnsibleDeployment의 처리 범위를 닫는다 */
        setPreviousCount(deployments.previous_count ?? Math.max(0, deployments.runs.length - 1)) /* 이전 개수를 새 상태로 갱신한다 */
        const latest = deployments.runs[0] /* 지정한 위치에서 최근을 읽는다 */
        activeRun.current = isWorking(latest) ? latest.run_id : undefined /* 조건에 맞춰 activeRun.current을 선택한다 */
        setRelease(deployments.source_revision) /* 릴리스를 새 상태로 갱신한다 */
        setDelivery(deployments.delivery) /* Delivery를 새 상태로 갱신한다 */
        setRuns(deployments.runs) /* 실행 목록을 새 상태로 갱신한다 */
        setLifecycle(deployments.lifecycle) /* Lifecycle를 새 상태로 갱신한다 */
        setLoadError(undefined) /* LoadError을 새 상태로 갱신한다 */
        if (activeRun.current) return activePollMs
        if (deployments.lifecycle.code === 'worker_registering') return 3_000
        return idleRefreshMs /* 예시 서비스 처리 결과를 호출부에 반환한다 */
      } catch (error) { /* 예시 서비스에서 처리 중 발생한 오류를 받아 처리한다 */
        if (obsolete()) return idleRefreshMs /* obsolete 조건에 해당하면 여기서 결과를 반환한다 */
        if (current && error instanceof ApiError && error.status === 404) { /* 현재 값이 비교 기준과 일치하는지 확인한다 */
          detailsAvailable = false /* 상세 내역 가용을 거짓으로 설정한다 */
          return 0 /* 0를 호출부에 반환한다 */
        } /* AnsibleDeployment의 처리 범위를 닫는다 */
        setLoadError(serviceIssue(error)) /* LoadError을 새 상태로 갱신한다 */
        return activeRun.current ? 4_000 : idleRefreshMs /* 예시 서비스 처리 결과를 호출부에 반환한다 */
      } /* AnsibleDeployment의 처리 범위를 닫는다 */
    }) /* AnsibleDeployment의 처리 범위를 닫는다 */
    refreshStatus.current = poll.refresh /* 예시 서비스의 refreshStatus.current을 정한다 */
    return () => { /* 예시 서비스 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
      poll.stop() /* 예시 서비스에서 stop을 호출한다 */
      refreshStatus.current = () => {} /* 예시 서비스에서 사용할 refreshStatus.current 함수를 정의한다 */
      activeRun.current = undefined /* activeRun.current 값이 아직 없음을 나타낸다 */
    } /* AnsibleDeployment의 처리 범위를 닫는다 */
  }, [base, pollEnabled, stackId]) /* 예시 서비스에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const lastRefresh = useRef({ refresh, terraformBusy, enabledScope }) /* 렌더링 사이에 lastRefresh을 보관할 참조를 만든다 */
  useEffect(() => { /* 예시 서비스 상태와 외부 동작을 동기화한다 */
    const previous = lastRefresh.current /* 예시 서비스의 이전을 정한다 */
    lastRefresh.current = { refresh, terraformBusy, enabledScope } /* 예시 서비스의 lastRefresh.current을 정한다 */
    if (enabledScope && previous.enabledScope && !terraformBusy && (previous.terraformBusy || refresh !== previous.refresh)) { /* 사용 여부 범위 값이 비교 기준과 일치하는지 확인한다 */
      refreshStatus.current() /* 예시 서비스에서 current을 호출한다 */
    } /* AnsibleDeployment의 처리 범위를 닫는다 */
  }, [refresh, terraformBusy, enabledScope]) /* 예시 서비스에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  function clearPending(action: Action) { /* 예시 서비스에서 대기 중인을 비운다 */
    delete pending.current[action] /* delete를 clearPending 처리에 사용한다 */
    try { sessionStorage.removeItem(storage + ':' + action) } catch { /* The server outcome is already known. */ } /* 예시 서비스 작업 중 발생할 예외를 이 범위에서 처리한다 */
  } /* clearPending의 처리 범위를 닫는다 */

  async function deploy(action: Action) { /* 작업을 받아 예시 서비스의 deploy 작업을 처리한다 */
    setRequestError(undefined) /* 요청 오류를 새 상태로 갱신한다 */
    if (!base || (action === 'start' ? startBlock : stopBlock) || submitRequest.current) { /* base 값이 비교 기준과 일치하는지 확인한다 */
      setFeedbackAction(action) /* FeedbackAction을 새 상태로 갱신한다 */
      if (enabledScope && !ownBusy && !terraformBusy) refreshStatus.current() /* 사용 여부 범위 조건에 따라 예시 서비스 처리를 나눈다 */
      return /* 예시 서비스 처리를 여기서 끝낸다 */
    } /* deploy의 처리 범위를 닫는다 */
    setFeedbackAction(undefined) /* FeedbackAction을 새 상태로 갱신한다 */
    const controller = new AbortController() /* 예시 서비스 요청을 취소할 제어 객체를 만든다 */
    submitRequest.current = controller /* 예시 서비스의 submitRequest.current을 정한다 */
    responseVersion.current++ /* 응답 버전을 deploy 처리에 사용한다 */
    const actionStorage = storage + ':' + action /* 예시 서비스의 작업 저장소를 정한다 */
    if (!pending.current[action]) { /* pending.current 조건이 성립하지 않는 경우를 처리한다 */
      try { pending.current[action] = JSON.parse(sessionStorage.getItem(actionStorage) ?? 'null') ?? undefined } /* 예시 서비스 작업 중 발생할 예외를 이 범위에서 처리한다 */
      catch { /* A new key can be generated if storage is unavailable. */ } /* 예시 서비스에서 처리 중 발생한 오류를 받아 처리한다 */
    } /* deploy의 처리 범위를 닫는다 */
    const latest = runs[0] /* 지정한 위치에서 최근을 읽는다 */
    const request = pending.current[action] ?? { /* 예시 서비스의 요청을 정한다 */
      id: crypto.randomUUID(), /* ID 항목에 대응하는 값을 지정한다 */
      retry_of: latest?.status === 'failed' && latest.action === action /* retry_of 항목에 대응하는 값을 지정한다 */
        && latest.vpc_id === lifecycle?.vpc_id ? latest.run_id : null, /* latest.vpc_id 조건도 함께 만족해야 한다 */
    } /* deploy의 처리 범위를 닫는다 */
    pending.current[action] = request /* pending.current에 키별 값을 기록한다 */
    try { sessionStorage.setItem(actionStorage, JSON.stringify(request)) } catch { /* The current tab retains the key. */ } /* 예시 서비스 작업 중 발생할 예외를 이 범위에서 처리한다 */
    setSubmitting(true) /* Submitting을 새 상태로 갱신한다 */
    try { /* 예시 서비스 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const result = await api<Deployment>(base, controller.signal, { action, retry_of: request.retry_of }, request.id) /* 비동기 작업을 마친 뒤 결과를 받는다 */
      if (!result.run_id || result.stack_id !== stackId || result.action !== action /* 예시 서비스의 스택 식별자 조건을 검사한다 */
        || (result.vpc_id && result.vpc_id !== vpcId)) throw new Error('Deployment scope changed') /* 앞 조건이 거짓이면 이 조건도 검사한다 */
      clearPending(action) /* 예시 서비스에서 clearPending을 호출한다 */
      if (!controller.signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
        activeRun.current = isWorking(result) ? result.run_id : undefined /* 조건에 맞춰 activeRun.current을 선택한다 */
        if (latest && latest.run_id !== result.run_id) setPreviousCount((count) => Math.min(19, count + 1)) /* 최근 값이 비교 기준과 일치하는지 확인한다 */
        setOwnedRun(result.run_id) /* OwnedRun을 새 상태로 갱신한다 */
        setRuns([result]) /* 실행 목록을 새 상태로 갱신한다 */
        notify({ id: 'service:' + result.run_id, title: actionLabels[action] + ' 접수', subtitle, status: 'pending' }) /* 예시 서비스에서 notify를 호출한다 */
      } /* deploy의 처리 범위를 닫는다 */
    } catch (error) { /* 예시 서비스에서 처리 중 발생한 오류를 받아 처리한다 */
      if (error instanceof ApiError && error.status < 500) clearPending(action) /* 오류 조건에 따라 예시 서비스 처리를 나눈다 */
      if (!controller.signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
        setFeedbackAction(action) /* FeedbackAction을 새 상태로 갱신한다 */
        setRequestError(serviceIssue(error, action)) /* 요청 오류를 새 상태로 갱신한다 */
      } /* deploy의 처리 범위를 닫는다 */
    } finally { /* 예시 서비스 성공 여부와 관계없이 마무리한다 */
      submitRequest.current = undefined /* submitRequest.current 값이 아직 없음을 나타낸다 */
      setSubmitting(false) /* Submitting을 새 상태로 갱신한다 */
      if (!controller.signal.aborted) refreshStatus.current() /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    } /* deploy의 처리 범위를 닫는다 */
  } /* deploy의 처리 범위를 닫는다 */

  const currentLifecycle = lifecycle?.vpc_id && vpcId && lifecycle.vpc_id !== vpcId ? undefined : lifecycle /* currentLifecycle 값을 결정할 조건을 비교한다 */
  const state = working ? (run?.action === 'stop' ? 'stopping' : 'starting') : currentLifecycle?.state /* 상태 값을 결정할 조건을 비교한다 */
  const reason = !working && currentLifecycle && stageDetails[currentLifecycle.code] /* 사유 값을 결정할 조건을 비교한다 */
  const anotherWork = !working && currentLifecycle?.code === 'state_busy' /* anotherWork 값을 결정할 조건을 비교한다 */
  const registering = !loadError && !working && currentLifecycle?.code === 'worker_registering'
  const unknown = Boolean(loadError || state === 'unknown' && reason) /* 미확인 값을 결정할 조건을 비교한다 */
  const pendingStatus = enabledScope && !currentLifecycle && !unknown /* 대기 중인 상태 값을 결정할 조건을 비교한다 */
  const stateLabel = checkingInventory ? '인프라 조회 중' : noVpc ? (terraformBusy ? '인프라 작업 중' : '인프라 미구성')
    : prerequisite ? '가동 조건 확인 필요' : anotherWork ? '다른 작업 진행 중' /* 조건에 맞춰 상태 라벨을 선택한다 */
    : registering ? '서비스 가동 준비 중' : unknown ? '배포 대상 확인 불가' : lifecycleLabels[state ?? 'unknown'] /* 예시 서비스 조건이 거짓일 때 사용할 값을 정한다 */
  const tone: Tone = checkingInventory || (noVpc && terraformBusy) ? 'blue' : prerequisite ? 'muted' : anotherWork || pendingStatus || registering ? 'blue' : unknown || state === 'partial' ? 'bad' /* 상태 색상 값을 결정할 조건을 비교한다 */
    : state === 'starting' || state === 'stopping' || state === 'updating' ? 'blue' : state === 'running' ? 'good' : 'muted' /* 예시 서비스 조건이 거짓일 때 사용할 값을 정한다 */
  const shownVpc = vpcId ?? currentLifecycle?.vpc_id /* 예시 서비스의 shownVpc를 정한다 */
  const seenAt = currentLifecycle?.observed_at /* 예시 서비스의 seenAt을 정한다 */
  const canShowDelivery = enabledScope && stackId && vpcId && delivery?.vpc_id === vpcId /* canShowDelivery 값을 결정할 조건을 비교한다 */
  const deliveryPending = Boolean(checkingInventory || registering || enabledScope && !lifecycle && !loadError) /* deliveryPending 값을 결정할 조건을 비교한다 */
  const deliveryMessage = noVpc ? (terraformBusy ? '인프라 작업이 끝나면 배포 대상을 확인합니다.' : '인프라 구성 후 예시 서비스를 가동하면 자동 배포를 설정할 수 있습니다.')
    : loadError ? loadError.reason : observationOnly ? '관측 전용 VPC의 배포 설정은 변경할 수 없습니다.' /* 조건에 맞춰 deliveryMessage를 선택한다 */
    : prerequisite ? prerequisite.reason : !vpcId ? 'VPC가 준비되면 배포 설정을 확인할 수 있습니다.' : '이 VPC의 배포 설정을 확인할 수 없습니다.' /* 예시 서비스 조건이 거짓일 때 사용할 값을 정한다 */
  return <section className="card panel ansible-deployment" aria-labelledby={title}>{/* 예시 서비스 구역을 배치한다 */}
    <header className="panel-heading ansible-service-heading">{/* 예시 서비스 머리글을 배치한다 */}
      <div className="ansible-service-headline">{/* 예시 서비스 영역을 배치한다 */}
        <div className="ansible-service-title">{/* 예시 서비스 영역을 배치한다 */}
          <h2 id={title}>예시 서비스</h2>{/* ‘예시 서비스’ 구역 제목을 표시한다 */}
          <span className={`ansible-service-state ${tone}`} role="status">{/* 예시 서비스 문구를 배치한다 */}
            <span aria-hidden="true"><ResourceMark status={{ tone, label: stateLabel }} /></span>{stateLabel}{/* 예시 서비스의 장식 요소를 화면 읽기 순서에서 뺀다 */}
          </span>{/* 예시 서비스 문구를 닫는다 */}
        </div>{/* 예시 서비스 영역을 닫는다 */}
        {(shownVpc || seenAt) && <p className="ansible-service-meta">{/* 표시 조건에 맞는 예시 서비스 내용만 렌더링한다 */}
          {shownVpc && <span>VPC <code>{shownVpc}</code></span>}{/* 표시 조건에 맞는 예시 서비스 내용만 렌더링한다 */}
          {seenAt && <time dateTime={seenAt}>확인 {formatTime(Date.parse(seenAt))} KST</time>}{/* 표시 조건에 맞는 예시 서비스 내용만 렌더링한다 */}
        </p>}{/* 예시 서비스 문단을 닫는다 */}
      </div>{/* 예시 서비스 영역을 닫는다 */}
      <div className="inventory-actions">{/* 예시 서비스 영역을 배치한다 */}
        <button className="btn btn-primary ops-button" type="button" /* 예시 서비스 작업 버튼을 화면에 배치한다 */
          disabled={Boolean(prerequisite || ownBusy || terraformBusy || registering)} onClick={() => void deploy('start')}>{/* 예시 서비스에서 클릭할 때 처리할 작업을 연결한다 */}
          <Play size={14} aria-hidden="true" />서비스 가동
        </button>{/* 1행 예시 서비스의 장식 요소를 화면 읽기 순서에서 뺀다 · 예시 서비스 버튼을 닫는다 */}
        <button className="btn btn-outline ops-button" type="button" /* 예시 서비스 작업 버튼을 화면에 배치한다 */
          disabled={Boolean(prerequisite || ownBusy || terraformBusy || registering)} onClick={() => void deploy('stop')}>{/* 예시 서비스에서 클릭할 때 처리할 작업을 연결한다 */}
          <Square size={14} aria-hidden="true" />서비스 중지
        </button>{/* 1행 예시 서비스의 장식 요소를 화면 읽기 순서에서 뺀다 · 예시 서비스 버튼을 닫는다 */}
      </div>{/* 예시 서비스 영역을 닫는다 */}
    </header>{/* 예시 서비스 머리글을 닫는다 */}
    <div className="console-service-feedback">{/* 예시 서비스 영역을 배치한다 */}
      <OperationFeedback action={feedbackAction && actionLabels[feedbackAction]} /* 예시 서비스에서 OperationFeedback을 렌더링한다 */
        guidance={requestError ?? (feedbackAction === 'start' ? startBlock : stopBlock)} />{/* guidance를 하위 컴포넌트에 전달한다 */}
    </div>{/* 예시 서비스 영역을 닫는다 */}
    {(stackId || reason || loadError) && <div className="deployment-summary">{/* 표시 조건에 맞는 예시 서비스 내용만 렌더링한다 */}
      {!prerequisite && (reason || loadError) && <p className="ansible-state-reason" role="status">{loadError?.reason ?? reason}</p>}{/* 표시 조건에 맞는 예시 서비스 내용만 렌더링한다 */}
      {canShowDelivery ? <AppDeliveryPanel key={stackId + ':' + vpcId} stackId={stackId} view={delivery} subtitle={subtitle} /* 표시 조건에 맞는 예시 서비스 내용만 렌더링한다 */
        busy={Boolean(ownBusy || terraformBusy || loadError)} /* 작업 진행 여부를 하위 컴포넌트에 전달한다 */
        onChange={next => { /* 예시 서비스에서 입력값이 바뀔 때 상태를 갱신한다 */
          responseVersion.current++ /* 응답 버전을 AnsibleDeployment 처리에 사용한다 */
          setDelivery(next) /* Delivery를 새 상태로 갱신한다 */
          refreshStatus.current() /* 예시 서비스에서 current을 호출한다 */
        }} /> : stackId && <DeliveryPlaceholder pending={deliveryPending} message={deliveryMessage} />}{/* AnsibleDeployment의 처리 단계를 마친다 */}
      {enabledScope && base && release ? <DeploymentRuns key={run?.run_id} runs={runs} registeredRevision={release} /* 표시 조건에 맞는 예시 서비스 내용만 렌더링한다 */
        endpoint={base} previousCount={previousCount} currentVpcId={shownVpc} /> /* 엔드포인트를 하위 컴포넌트에 전달한다 */
        : deliveryPending && <section className="deployment-latest deployment-execution-card" aria-busy="true">{/* 예시 서비스 조건이 거짓일 때 사용할 값을 정한다 */}
          <div className="deployment-run-line"><strong>최근 가동·중지</strong></div>{/* ‘최근 가동·중지’ 영역을 표시한다 */}
          <LoadingRows label="최근 서비스 실행 조회 중" count={1} />{/* 예시 서비스에서 LoadingRows을 렌더링한다 */}
        </section>}{/* 예시 서비스 구역을 닫는다 */}
    </div>}{/* 예시 서비스 영역을 닫는다 */}
  </section> /* 예시 서비스 구역을 닫는다 */
} /* AnsibleDeployment의 처리 범위를 닫는다 */
