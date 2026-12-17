import { usePageVisible } from '../../observations/visibility' /* 모의 장애에 필요한 visibility 모듈을 불러온다 */
import { ApiError, jsonPost, requestJson } from '../../api/client.ts' /* 모의 장애에 필요한 client.ts 모듈을 불러온다 */
import { ConfirmDialog } from '../../components/Dialog' /* 모의 장애에 필요한 Dialog 모듈을 불러온다 */
import { ChevronDown, CircleCheck, CircleHelp, CircleX, Clock3 } from 'lucide-react' /* 모의 장애에 쓸 아이콘을 선택한다 */
import { useEffect, useId, useRef, useState } from 'react' /* 모의 장애에 필요한 React 기능을 불러온다 */
import { resultLabel, resultSteps } from './failoverPresentation' /* 모의 장애에 필요한 failoverPresentation 모듈을 불러온다 */
import { canStartDemo, sameFailoverScope } from './failoverScope' /* 모의 장애에 필요한 failoverScope 모듈을 불러온다 */
import type { DemoAction as Kind, FailoverScope, Workload } from './failoverScope' /* failoverScope에서 타입 정보만 가져온다 */
import { formatTime } from '../../utils/time' /* 모의 장애에 필요한 time 모듈을 불러온다 */
import { idleRefreshMs, operationPollInterval, startPolling } from '../../observations/polling' /* 모의 장애에 필요한 polling 모듈을 불러온다 */

export type { Workload } from './failoverScope' /* 내보내기를 모의 장애 처리에 사용한다 */
type Phase = 'requested' | 'running' | 'restoring' | 'completed' | 'unverified' | 'failed' /* 모의 장애에서 사용할 Phase 타입을 정의한다 */
export type DemoNode = { id: string; name: string; zone: string } /* 모의 장애에서 사용할 DemoNode 타입을 정의한다 */
type HttpEvidence = { node: DemoNode; http_status: number; requested_at: string } /* 모의 장애에서 사용할 HttpEvidence 타입을 정의한다 */
export type DemoWrite = { node: DemoNode; via: DemoNode; observed_at: string } /* 모의 장애에서 사용할 DemoWrite 타입을 정의한다 */
export type DemoRun = { manual_start?: boolean; run_id: string; stack_id: string; vpc_id: string; workload?: Workload; kind: Kind; phase: Phase; target: DemoNode; /* 모의 장애에서 사용할 DemoRun 타입을 정의한다 */
  standby?: DemoNode | null; db_promoted_at?: string | null; db_write?: DemoWrite | null; db_replica_rejoined_at?: string | null; /* Standby 항목에 대응하는 값을 지정한다 */
  restore_requested_at?: string | null; ec2_running_at?: string | null; monitor_start_at?: string | null; monitor_zone?: string | null; /* 복원 요청 시각 항목에 대응하는 값을 지정한다 */
  systemd_restart_at?: string | null; db_primary_returned_at?: string | null; autonomous?: boolean; /* systemd_restart_at 항목에 대응하는 값을 지정한다 */
  accepted_at?: string | null; outage_at: string | null; other_response: HttpEvidence | null; recovered_response: HttpEvidence | null; message: string | null } /* 접수 시각 항목에 대응하는 값을 지정한다 */
type WorkloadView = { target: DemoNode | null; primary?: DemoNode | null; standby?: DemoNode | null; message: string | null; run: DemoRun | null; /* 모의 장애에서 사용할 WorkloadView 타입을 정의한다 */
  manual_start?: boolean; replica_target?: boolean; service_enabled: boolean; ec2_enabled: boolean; ec2_message?: string | null; autonomous_recovery?: boolean } /* 수동 시작 항목에 대응하는 값을 지정한다 */
type View = { stack_id: string; vpc_id: string | null; scope?: FailoverScope; message?: string | null; /* 모의 장애에서 사용할 View 타입을 정의한다 */
  workloads?: Partial<Record<Workload, WorkloadView>>; active_run?: DemoRun | null } /* 워크로드 목록 항목에 대응하는 값을 지정한다 */
type Selection = { manual: boolean; replica: boolean; scope: FailoverScope; kind: Kind; target: DemoNode; standby?: DemoNode | null } /* 모의 장애에서 사용할 Selection 타입을 정의한다 */

export const workloadNames = { web: 'Web', api: 'FastAPI', db: 'PostgreSQL' } /* 모의 장애의 워크로드 이름 목록을 정한다 */
const services = { web: 'Nginx', api: 'FastAPI', db: 'PostgreSQL' } /* 모의 장애의 서비스 목록을 정한다 */
const actionLabels: Record<Kind, string> = { service: '모의 서비스 중지', ec2: '모의 서버 중지' } /* 모의 장애의 작업 라벨 목록을 정한다 */
const isDemoInProgress = (run?: DemoRun | null) => run?.phase === 'requested' || run?.phase === 'running' || run?.phase === 'restoring' /* 모의 장애에서 사용할 isDemoInProgress 함수를 정의한다 */
const reviewPollMs = 5_000 /* 모의 장애의 reviewPollMs을 정한다 */

async function requestFailoverDemo<T>(path: string, signal: AbortSignal, body?: object, key?: string): Promise<T> { /* 모의 장애 조회와 실행에 공통 요청 처리를 적용한다 */
  return requestJson<T>(path, '모의 장애 요청을 확인하지 못했습니다.', { /* 모의 장애 처리 결과를 호출부에 반환한다 */
    signal: AbortSignal.any([signal, AbortSignal.timeout(30_000)]), /* 신호 항목에 대응하는 값을 지정한다 */
    ...(body && jsonPost(body, key)), /* 모의 장애에서 를 호출한다 */
  }) /* requestFailoverDemo의 처리 범위를 닫는다 */
} /* requestFailoverDemo의 처리 범위를 닫는다 */

function FailoverResult({ run }: { run: DemoRun }) { /* 선택한 서비스의 중지부터 응답 복귀까지 확인된 근거만 표시한다 */
  const steps = resultSteps(run) /* resultSteps 호출 결과를 단계 목록 값으로 사용한다 */
  const icon = run.phase === 'completed' ? <CircleCheck /> : run.phase === 'failed' ? <CircleX /> /* 아이콘 값을 결정할 조건을 비교한다 */
    : run.phase === 'unverified' ? <CircleHelp /> : <Clock3 /> /* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */
  const status = <>{/* 모의 장애의 상태를 정한다 */}
    <span className="demo-result-icon" aria-hidden="true">{icon}</span>{/* 모의 장애의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    <span className="demo-result-title" role="status">{/* 모의 장애 문구를 배치한다 */}
      <span>{run.kind === 'service' ? '서비스 중지' : '서버 중지'}</span>{/* run.kind를 문구에 표시한다 */}
      <strong>{resultLabel(run)}</strong>{/* 모의 장애 강조 문구를 배치한다 */}
    </span>{/* 모의 장애 문구를 닫는다 */}
  </> /* 모의 장애에서 여러 요소를 추가 태그 없이 묶는다 */
  return <div className="availability-drill-result" data-phase={run.phase}>{/* 모의 장애 영역을 배치한다 */}
    {run.workload === 'db' && run.db_promoted_at && run.standby && <p className="demo-promotion" role="status">{/* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */}
      리더 변경 · {run.target.name} → {run.standby.name}{/* ‘리더 변경 ·’ 문구를 모의 장애에 포함한다 */}
    </p>}{/* 모의 장애 문단을 닫는다 */}
    {steps.length || run.message ? <details>{/* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */}
      <summary>{status}<span className="demo-toggle">상세<ChevronDown size={15} aria-hidden="true" /></span></summary>{/* ‘상세’ 펼침 제목을 표시한다 */}
      <div className="demo-details">{/* 모의 장애 영역을 배치한다 */}
        {run.message && <p>{run.message}</p>}{/* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */}
        {steps.length > 0 && <ol aria-label="시연 기록">{/* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */}
          {steps.map(({ at, label, note }) => <li key={label}>{/* 단계 목록을 순서대로 화면에 표시한다 */}
            <time dateTime={at}>{formatTime(Date.parse(at))} KST</time>{/* 모의 장애 시각을 배치한다 */}
            <span>{label}{note && <small>{note}</small>}</span>{/* 라벨을 문구에 표시한다 */}
          </li>)}{/* 모의 장애 목록 항목을 닫는다 */}
        </ol>}{/* 모의 장애 순서 목록을 닫는다 */}
      </div>{/* 모의 장애 영역을 닫는다 */}
    </details> : <div className="demo-progress">{status}</div>}{/* 모의 장애 상세 영역을 닫는다 */}
  </div> /* 모의 장애 영역을 닫는다 */
} /* FailoverResult의 처리 범위를 닫는다 */

function FailoverTarget({ node, role }: { node: DemoNode; role?: string }) { /* 중지할 노드와 역할을 실행 전에 확인할 수 있게 표시한다 */
  return <p className="demo-confirm-target">{/* 모의 장애 문단을 배치한다 */}
    {role && <span>{role}</span>}<strong>{node.name}</strong>{/* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */}
    <span>{node.zone}</span><code>{node.id}</code>{/* node.zone를 문구에 표시한다 */}
  </p> /* 모의 장애 문단을 닫는다 */
} /* FailoverTarget의 처리 범위를 닫는다 */

export function FailoverDemo({ stackId, vpcId, nodeId, workload, healthKey, busy, onObservation, onPrimary, serviceButton, serverMode }: { /* 모의 장애의 FailoverDemo를 화면에 구성한다 */
  serverMode?: string /* 서버 실행 모드 항목에 대응하는 값을 지정한다 */
  serviceButton?: React.ReactNode /* 서비스 버튼 항목에 대응하는 값을 지정한다 */
  healthKey?: string /* 상태 검사 키 항목에 대응하는 값을 지정한다 */
  stackId: string; vpcId: string; nodeId: string; workload: Workload; busy: boolean; onObservation: (run?: DemoRun) => void /* 스택 ID 항목에 대응하는 값을 지정한다 */
  onPrimary: (current?: { vpc: string; selected: string; id: string }) => void /* onPrimary 호출에 필요한 인수를 정한다 */
}) { /* FailoverDemo의 처리 단계를 마친다 */
  const base = '/api/stacks/' + encodeURIComponent(stackId) + '/failover-demo' /* base를 현재 값에 맞춰 구성한다 */
  const scope: FailoverScope = { vpc_id: vpcId, node_id: nodeId, workload } /* 모의 장애의 범위를 정한다 */
  const details = base + '?' + new URLSearchParams({ ...scope, unified: 'true' }) /* 모의 장애의 상세 내역을 정한다 */
  const [view, setView] = useState<View>() /* 화면을 화면 상태로 두고 갱신 함수를 받는다 */
  const [requested, setRequested] = useState<Kind>() /* 요청을 화면 상태로 두고 갱신 함수를 받는다 */
  const [loadError, setLoadError] = useState('') /* loadError을 화면 상태로 두고 갱신 함수를 받는다 */
  const [submitError, setSubmitError] = useState('') /* submitError을 화면 상태로 두고 갱신 함수를 받는다 */
  const visible = usePageVisible() /* 모의 장애에서 표시 여부를 관리할 훅을 호출한다 */
  const [checking, setChecking] = useState(false) /* checking을 화면 상태로 두고 갱신 함수를 받는다 */
  const [sending, setSending] = useState(false) /* sending을 화면 상태로 두고 갱신 함수를 받는다 */
  const [selected, setSelected] = useState<Selection>() /* 선택한을 화면 상태로 두고 갱신 함수를 받는다 */
  const version = useRef(0) /* 렌더링 사이에 버전을 보관할 참조를 만든다 */
  const observedRun = useRef<DemoRun | undefined>(undefined) /* 렌더링 사이에 관측 실행을 보관할 참조를 만든다 */
  const refreshStatus = useRef<() => void>(() => {}) /* 렌더링 사이에 refreshStatus을 보관할 참조를 만든다 */
  const mutation = useRef<AbortController | undefined>(undefined) /* 렌더링 사이에 mutation을 보관할 참조를 만든다 */
  const pending = useRef<{ key: string; selection: Selection } | undefined>(undefined) /* 렌더링 사이에 대기 중인을 보관할 참조를 만든다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */
  const heading = useRef<HTMLHeadingElement>(null) /* 렌더링 사이에 heading을 보관할 참조를 만든다 */
  const trigger = useRef<HTMLButtonElement | null>(null) /* 렌더링 사이에 계기를 보관할 참조를 만든다 */
  const dialogId = useId() /* 모의 장애에서 대화상자 ID를 관리할 훅을 호출한다 */

  const matchesSelectedVpc = (run: DemoRun) => run.stack_id === stackId && run.vpc_id === vpcId /* 모의 장애에서 사용할 matchesSelectedVpc 함수를 정의한다 */
    && run.target?.id === nodeId && (run.workload ?? 'web') === workload /* run.target 조건도 함께 만족해야 한다 */
  const scoped = view?.stack_id === stackId && view.vpc_id === vpcId && sameFailoverScope(view.scope, scope) ? view : undefined /* scoped 값을 결정할 조건을 비교한다 */
  const candidate = scoped?.workloads?.[workload] /* 모의 장애의 후보를 정한다 */
  const run = candidate?.run && matchesSelectedVpc(candidate.run) ? candidate.run : undefined /* 실행 값을 결정할 조건을 비교한다 */
  useEffect(() => { /* 모의 장애 상태와 외부 동작을 동기화한다 */
    onObservation(!loadError && run?.autonomous ? run : undefined) /* 모의 장애에서 onObservation을 호출한다 */
    return () => onObservation(undefined) /* 모의 장애 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
  }, [run, loadError, onObservation]) /* 모의 장애에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  const primaryId = !loadError && workload === 'db' ? candidate?.primary?.id : undefined /* Primary ID 값을 결정할 조건을 비교한다 */
  useEffect(() => { /* 모의 장애 상태와 외부 동작을 동기화한다 */
    if (!primaryId) return /* Primary ID 조건이 성립하지 않는 경우를 처리한다 */
    onPrimary({ vpc: vpcId, selected: nodeId, id: primaryId }) /* 모의 장애에서 onPrimary를 호출한다 */
    return () => onPrimary(undefined) /* 모의 장애 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
  }, [onPrimary, primaryId, nodeId, vpcId]) /* 모의 장애에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const activeRun = scoped?.active_run ?? (isDemoInProgress(run) ? run : undefined) /* 조건에 맞춰 활성 실행을 선택한다 */
  const matchesMode = serverMode === 'manual' ? candidate?.manual_start === true /* matchesMode 값을 결정할 조건을 비교한다 */
    : serverMode === 'automatic' && candidate?.manual_start !== true /* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */
  const disabled = !visible || busy || isDemoInProgress(activeRun) || sending || Boolean(loadError) || !scoped /* 비활성 상태 값을 결정할 조건을 비교한다 */

  useEffect(() => { /* 모의 장애 상태와 외부 동작을 동기화한다 */
    if (!visible && requested) setChecking(true) /* 표시 여부 조건이 성립하지 않는 경우를 처리한다 */
  }, [visible, requested]) /* 모의 장애에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 모의 장애 상태와 외부 동작을 동기화한다 */
    let detailAvailable = true /* 상세 정보 가용을 참으로 설정한다 */
    let nextFullRead = 0 /* 모의 장애의 nextFullRead를 정한다 */
    const poll = startPolling(async (signal) => { /* poll 값을 결정할 조건을 비교한다 */
      if (mutation.current) return reviewPollMs /* mutation.current 조건에 해당하면 여기서 결과를 반환한다 */
      const observedVersion = version.current /* 모의 장애의 관측 버전을 정한다 */
      const obsolete = () => signal.aborted || observedVersion !== version.current /* 모의 장애에서 사용할 obsolete 함수를 정의한다 */
      const current = observedRun.current /* 모의 장애의 현재를 정한다 */
      try { /* 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다 */
        if (detailAvailable && current && isDemoInProgress(current) && performance.now() < nextFullRead) { /* 상세 정보 가용 조건에 따라 모의 장애 처리를 나눈다 */
          const progressPath = base + '/runs/' + encodeURIComponent(current.run_id) + '?' + new URLSearchParams({ /* 모의 장애의 진행률 경로를 정한다 */
            vpc_id: vpcId, node_id: nodeId, workload, /* VPC ID 항목에 대응하는 값을 지정한다 */
          }) /* FailoverDemo의 처리 범위를 닫는다 */
          let progress: DemoRun /* let을 FailoverDemo 처리에 사용한다 */
          try { /* 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다 */
            progress = await requestFailoverDemo<DemoRun>(progressPath, signal) /* 비동기 작업을 마친 뒤 진행률을 받는다 */
          } catch (error) { /* 모의 장애에서 처리 중 발생한 오류를 받아 처리한다 */
            if (obsolete()) return reviewPollMs /* obsolete 조건에 해당하면 여기서 결과를 반환한다 */
            if (error instanceof ApiError && error.status === 404) { /* 오류 값이 비교 기준과 일치하는지 확인한다 */
              detailAvailable = false /* 상세 정보 가용을 거짓으로 설정한다 */
              return 0 /* 0를 호출부에 반환한다 */
            } /* FailoverDemo의 처리 범위를 닫는다 */
            throw error /* 모의 장애 오류를 호출한 곳에 전달한다 */
          } /* FailoverDemo의 처리 범위를 닫는다 */
          if (obsolete()) return reviewPollMs /* obsolete 조건에 해당하면 여기서 결과를 반환한다 */
          if (!matchesSelectedVpc(progress) || progress.run_id !== current.run_id) throw new Error('선택한 서버의 시연 결과를 확인할 수 없습니다.') /* matchesSelectedVpc 값이 비교 기준과 일치하는지 확인한다 */
          observedRun.current = progress /* 모의 장애의 observedRun.current을 정한다 */
          setView((previous) => { /* 화면을 새 상태로 갱신한다 */
            const item = previous?.workloads?.[workload] /* 모의 장애의 항목을 정한다 */
            if (!previous || !item) return previous /* 이전 조건에 해당하면 여기서 결과를 반환한다 */
            const active = isDemoInProgress(progress) /* isDemoInProgress 호출 결과를 활성 값으로 사용한다 */
            return { ...previous, active_run: active ? progress : null, workloads: { /* 모의 장애 처리 결과를 호출부에 반환한다 */
              ...previous.workloads, [workload]: { ...item, run: progress }, /* 모의 장애에서 앞 단계의 결과에 previous.workloads, 처리를 이어 간다 */
            } } /* FailoverDemo의 처리 범위를 닫는다 */
          }) /* FailoverDemo의 처리 범위를 닫는다 */
          setLoadError('') /* LoadError을 새 상태로 갱신한다 */
          if (isDemoInProgress(progress) && ((progress.outage_at && !current.outage_at) /* isDemoInProgress 조건에 따라 모의 장애 처리를 나눈다 */
            || (progress.db_promoted_at && !current.db_promoted_at))) { /* 앞 조건이 거짓이면 이 조건도 검사한다 */
            nextFullRead = 0 /* 모의 장애의 nextFullRead를 정한다 */
            return 0 /* 0를 호출부에 반환한다 */
          } /* FailoverDemo의 처리 범위를 닫는다 */
          return isDemoInProgress(progress) ? operationPollInterval : 0 /* isDemoInProgress 호출 결과를 반환한다 */
        } /* FailoverDemo의 처리 범위를 닫는다 */
        const data = await requestFailoverDemo<View>(details, signal) /* 비동기 작업을 마친 뒤 데이터를 받는다 */
        if (obsolete()) return reviewPollMs /* obsolete 조건에 해당하면 여기서 결과를 반환한다 */
        if (data?.stack_id !== stackId || (data.vpc_id !== null && data.vpc_id !== vpcId)) { /* 모의 장애의 VPC 식별자 조건을 검사한다 */
          throw new Error('VPC와 대상을 다시 확인하세요.') /* 모의 장애 오류를 호출한 곳에 전달한다 */
        } /* FailoverDemo의 처리 범위를 닫는다 */
        if (!data.scope) throw new Error('관리 API를 업데이트하세요.') /* data.scope 조건이 성립하지 않는 경우를 처리한다 */
        if (!sameFailoverScope(data.scope, { vpc_id: vpcId, node_id: nodeId, workload })) { /* 모의 장애의 VPC 식별자 조건을 검사한다 */
          throw new Error('조회 대상이 다릅니다. 서버를 다시 선택하세요.') /* 모의 장애 오류를 호출한 곳에 전달한다 */
        } /* FailoverDemo의 처리 범위를 닫는다 */
        setChecking(false) /* Checking을 새 상태로 갱신한다 */
        setView(data) /* 화면을 새 상태로 갱신한다 */
        setLoadError('') /* LoadError을 새 상태로 갱신한다 */
        nextFullRead = performance.now() + reviewPollMs /* now 호출 결과를 nextFullRead 값으로 사용한다 */
        const latest = data.workloads?.[workload]?.run /* 모의 장애의 최근을 정한다 */
        observedRun.current = latest && matchesSelectedVpc(latest) ? latest : undefined /* observedRun.current 값을 결정할 조건을 비교한다 */
        const submitted = pending.current /* 모의 장애의 제출을 정한다 */
        if (submitted && latest?.run_id === submitted.key && matchesSelectedVpc(latest)) { /* 제출 값이 비교 기준과 일치하는지 확인한다 */
          pending.current = undefined /* pending.current 값이 아직 없음을 나타낸다 */
          setSubmitError('') /* SubmitError을 새 상태로 갱신한다 */
        } /* FailoverDemo의 처리 범위를 닫는다 */
        if (isDemoInProgress(observedRun.current)) return detailAvailable ? operationPollInterval : reviewPollMs /* isDemoInProgress 조건에 해당하면 여기서 결과를 반환한다 */
        return isDemoInProgress(data.active_run) || dialog.current?.open ? reviewPollMs /* isDemoInProgress 호출 결과를 반환한다 */
          : workload === 'db' ? undefined : idleRefreshMs /* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */
      } catch (error) { /* 모의 장애에서 처리 중 발생한 오류를 받아 처리한다 */
        if (obsolete()) return reviewPollMs /* obsolete 조건에 해당하면 여기서 결과를 반환한다 */
        setChecking(false) /* Checking을 새 상태로 갱신한다 */
        setLoadError(error instanceof ApiError && error.status === 404 /* LoadError을 새 상태로 갱신한다 */
          ? '시연 정보 없음 · 스택과 API 버전을 확인하세요.' /* 모의 장애 조건이 참일 때 사용할 값을 정한다 */
          : error instanceof Error && error.name === 'TimeoutError' /* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */
            ? '상태 조회가 늦어지고 있습니다. 다시 확인해 주세요.' /* 모의 장애 조건이 참일 때 사용할 값을 정한다 */
            : error instanceof Error ? error.message : '모의 장애 상태를 읽지 못했습니다.') /* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */
        nextFullRead = 0 /* 모의 장애의 nextFullRead를 정한다 */
        if (isDemoInProgress(observedRun.current) || pending.current || dialog.current?.open) return reviewPollMs /* isDemoInProgress 조건에 해당하면 여기서 결과를 반환한다 */
        return error instanceof ApiError && error.status < 500 ? undefined : idleRefreshMs /* 모의 장애 처리 결과를 호출부에 반환한다 */
      } /* FailoverDemo의 처리 범위를 닫는다 */
    }) /* FailoverDemo의 처리 범위를 닫는다 */
    refreshStatus.current = () => { nextFullRead = 0; poll.refresh() } /* 모의 장애에서 사용할 refreshStatus.current 함수를 정의한다 */
    return () => { /* 모의 장애 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
      poll.stop() /* 모의 장애에서 stop을 호출한다 */
      refreshStatus.current = () => {} /* 모의 장애에서 사용할 refreshStatus.current 함수를 정의한다 */
      observedRun.current = undefined /* observedRun.current 값이 아직 없음을 나타낸다 */
      mutation.current?.abort() /* 이전 모의 장애 요청을 중단한다 */
    } /* FailoverDemo의 처리 범위를 닫는다 */
  }, [base, details, stackId, vpcId, nodeId, workload]) /* 모의 장애에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  // Re-read eligibility after a health transition. Never mutate a frozen demo selection.
  // Changing the policy refreshes eligibility without cancelling an in-flight stop.
  const eligibility = JSON.stringify([healthKey, serverMode]) /* stringify 호출 결과를 eligibility 값으로 사용한다 */
  const lastHealth = useRef(eligibility) /* 렌더링 사이에 마지막 상태 검사를 보관할 참조를 만든다 */
  useEffect(() => { /* 모의 장애 상태와 외부 동작을 동기화한다 */
    if (requested || sending || lastHealth.current === eligibility) return /* 요청 값이 비교 기준과 일치하는지 확인한다 */
    lastHealth.current = eligibility /* 모의 장애의 lastHealth.current을 정한다 */
    refreshStatus.current() /* 모의 장애에서 current을 호출한다 */
  }, [eligibility, requested, sending]) /* 모의 장애에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  function allowed(kind: Kind) { /* 유형을 받아 모의 장애의 allowed 작업을 처리한다 */
    return !disabled && (kind !== 'ec2' || matchesMode) && canStartDemo(scope, kind, candidate) /* 모의 장애의 조건 충족 여부를 반환한다 */
  } /* allowed의 처리 범위를 닫는다 */

  // Open immediately. Only a matching, permitted read can populate the target.
  // Once shown, keep that selection frozen even when the DB changes leaders.
  useEffect(() => { /* 모의 장애 상태와 외부 동작을 동기화한다 */
    if (!requested || selected || disabled || !dialog.current?.open || !candidate?.target) return /* 요청 조건이 성립하지 않는 경우를 처리한다 */
    const checked = { vpc_id: vpcId, node_id: nodeId, workload } /* 모의 장애의 확인을 정한다 */
    if ((requested !== 'ec2' || matchesMode) && canStartDemo(checked, requested, candidate)) { /* 요청 값이 비교 기준과 일치하는지 확인한다 */
      setSelected({ scope: checked, kind: requested, target: candidate.target, standby: candidate.standby, manual: !!candidate.manual_start, replica: !!candidate.replica_target }) /* 선택한을 새 상태로 갱신한다 */
    } /* FailoverDemo의 처리 범위를 닫는다 */
  }, [requested, selected, disabled, candidate, matchesMode, vpcId, nodeId, workload]) /* 모의 장애에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  function confirm(kind: Kind, button: HTMLButtonElement) { /* 유형, 버튼을 받아 모의 장애의 confirm 작업을 처리한다 */
    if (dialog.current?.open || mutation.current || isDemoInProgress(activeRun)) return /* dialog.current 조건에 따라 모의 장애 처리를 나눈다 */
    setSubmitError('') /* SubmitError을 새 상태로 갱신한다 */
    setRequested(kind) /* 요청을 새 상태로 갱신한다 */
    trigger.current = button /* 모의 장애의 trigger.current을 정한다 */
    if (candidate?.target && allowed(kind)) { /* 후보 조건에 따라 모의 장애 처리를 나눈다 */
      setSelected({ scope, kind, target: candidate.target, standby: candidate.standby, manual: !!candidate.manual_start, replica: !!candidate.replica_target }) /* 선택한을 새 상태로 갱신한다 */
    } /* confirm의 처리 범위를 닫는다 */
    // Freeze the target above, but never submit from the initial readiness snapshot.
    setChecking(true) /* Checking을 새 상태로 갱신한다 */
    if (view || loadError) { /* 화면 조건에 따라 모의 장애 처리를 나눈다 */
      version.current++ /* 버전을 confirm 처리에 사용한다 */
      refreshStatus.current() /* 모의 장애에서 current을 호출한다 */
    } /* confirm의 처리 범위를 닫는다 */
    dialog.current?.showModal() /* 대화상자를 confirm 처리에 사용한다 */
  } /* confirm의 처리 범위를 닫는다 */

  async function submit(body: object, key: string) { /* 본문, 키를 받아 모의 장애의 submit 작업을 처리한다 */
    if (mutation.current) return /* mutation.current 조건에 따라 모의 장애 처리를 나눈다 */
    const controller = new AbortController() /* 모의 장애 요청을 취소할 제어 객체를 만든다 */
    mutation.current = controller /* 모의 장애의 mutation.current을 정한다 */
    version.current++ /* 버전을 submit 처리에 사용한다 */
    setSending(true) /* Sending을 새 상태로 갱신한다 */
    setSubmitError('') /* SubmitError을 새 상태로 갱신한다 */
    try { /* 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const result = await requestFailoverDemo<DemoRun>(base, controller.signal, body, key) /* 비동기 작업을 마친 뒤 결과를 받는다 */
      if (!matchesSelectedVpc(result) || result.run_id !== key) throw new Error('선택한 서버의 시연 결과를 확인할 수 없습니다.') /* matchesSelectedVpc 값이 비교 기준과 일치하는지 확인한다 */
      pending.current = undefined /* pending.current 값이 아직 없음을 나타낸다 */
      if (!controller.signal.aborted) observedRun.current = result /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      if (!controller.signal.aborted) setView((previous) => { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
        if (!previous) return previous /* 이전 조건에 해당하면 여기서 결과를 반환한다 */
        const update = { run: result, service_enabled: false, ec2_enabled: false } /* 모의 장애의 갱신을 정한다 */
        const previousCandidate = previous.workloads?.[workload] /* 모의 장애의 이전 후보를 정한다 */
        return { ...previous, active_run: isDemoInProgress(result) ? result : null, /* 모의 장애 처리 결과를 호출부에 반환한다 */
          workloads: previousCandidate && previous.workloads ? { ...previous.workloads, [workload]: { ...previousCandidate, ...update } } : previous.workloads } /* 워크로드 목록 항목에 대응하는 값을 지정한다 */
      }) /* submit의 처리 범위를 닫는다 */
    } catch (error) { /* 모의 장애에서 처리 중 발생한 오류를 받아 처리한다 */
      if (error instanceof ApiError && error.status < 500) pending.current = undefined /* 오류 값이 있는지 확인한다 */
      if (!controller.signal.aborted) setSubmitError(error instanceof ApiError /* 취소되지 않은 요청만 후속 처리를 진행한다 */
        ? error.message : '중지 요청의 접수 여부를 다시 확인합니다.') /* 모의 장애 조건이 참일 때 사용할 값을 정한다 */
    } finally { /* 모의 장애 성공 여부와 관계없이 마무리한다 */
      version.current++ /* 버전을 submit 처리에 사용한다 */
      if (mutation.current === controller) { /* mutation.current 값이 비교 기준과 일치하는지 확인한다 */
        mutation.current = undefined /* mutation.current 값이 아직 없음을 나타낸다 */
        setSending(false) /* Sending을 새 상태로 갱신한다 */
        if (!controller.signal.aborted) refreshStatus.current() /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } /* submit의 처리 범위를 닫는다 */
    } /* submit의 처리 범위를 닫는다 */
  } /* submit의 처리 범위를 닫는다 */

  function reviewed(selection: Selection) { /* 선택 정보를 받아 모의 장애의 reviewed 작업을 처리한다 */
    return sameFailoverScope(selection.scope, scope) && selection.target.id === nodeId /* sameFailoverScope 호출 결과를 반환한다 */
      && selection.manual === !!candidate?.manual_start && selection.replica === !!candidate?.replica_target /* selection.manual 조건도 함께 만족해야 한다 */
      && candidate?.target?.id === nodeId && candidate.standby?.id === selection.standby?.id /* 후보 조건도 함께 만족해야 한다 */
  } /* reviewed의 처리 범위를 닫는다 */

  function launch() { /* 모의 장애에서 launch 작업을 처리한다 */
    if (checking || !selected || !reviewed(selected) || !allowed(selected.kind) || mutation.current) return /* checking 조건에 따라 모의 장애 처리를 나눈다 */
    const { kind, standby } = selected /* 모의 장애의 유형을 정한다 */
    const previous = pending.current?.selection /* 모의 장애의 이전을 정한다 */
    if (!previous || previous.kind !== kind || !reviewed(previous)) { /* 이전 값이 비교 기준과 일치하는지 확인한다 */
      pending.current = { key: crypto.randomUUID(), selection: selected } /* 모의 장애의 pending.current을 정한다 */
    } /* launch의 처리 범위를 닫는다 */
    dialog.current?.close() /* 대화상자를 launch 처리에 사용한다 */
    const payload = { ...selected.scope, kind, ...(selected.manual && { manual_start: true }), ...(selected.replica && { replica_target: true }), ...(standby && { standby_id: standby.id }) } /* 전송 데이터 값을 결정할 조건을 비교한다 */
    const key = pending.current?.key /* 모의 장애의 키를 정한다 */
    if (key) void submit(payload, key) /* 키 조건에 따라 모의 장애 처리를 나눈다 */
  } /* launch의 처리 범위를 닫는다 */

  const changed = selected && !reviewed(selected) /* 변경된 값을 결정할 조건을 비교한다 */
  const notice = isDemoInProgress(activeRun) ? (isDemoInProgress(run) ? '' : '이 VPC에서 다른 시연 진행 중') /* 조건에 맞춰 안내를 선택한다 */
    : busy ? '인프라·서비스 작업 후 시연할 수 있습니다.' /* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */
    : !scoped ? view?.message ?? (!loadError ? '상태 확인 중' : '') /* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */
    : candidate && candidate.autonomous_recovery !== true ? '자체 복구 확인을 위해 관리 API를 업데이트하세요.' /* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */
    : candidate?.target?.id !== nodeId ? candidate?.message || scoped.message || '시연 조건 미확인' /* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */
    : '' /* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */
  const reason = (kind: Kind) => { /* 모의 장애에서 사용할 사유 함수를 정의한다 */
    if (loadError || notice) return loadError || notice /* loadError 조건에 해당하면 여기서 결과를 반환한다 */
    if (allowed(kind)) return '' /* 허용된 조건에 해당하면 여기서 결과를 반환한다 */
    return (kind === 'ec2' ? candidate?.ec2_message : candidate?.message) /* 모의 장애의 조건 충족 여부를 반환한다 */
      || candidate?.message || '대상과 복구 설정을 확인하세요.' /* 앞 조건이 거짓이면 이 조건도 검사한다 */
  } /* reason의 처리 범위를 닫는다 */
  const unified = Boolean(serviceButton) /* Boolean 호출 결과를 unified 값으로 사용한다 */
  const manualMode = isDemoInProgress(run) && run?.kind === 'ec2' ? run.manual_start : serverMode === 'manual' /* 수동 실행 모드 값을 결정할 조건을 비교한다 */
  const label = (kind: Kind) => unified ? '서버 복구 시연' : actionLabels[kind] /* 모의 장애에서 사용할 라벨 함수를 정의한다 */
  const serviceReason = unified ? '' : reason('service') /* 조건에 맞춰 서비스 사유를 선택한다 */
  const serverReason = reason('ec2') /* reason 호출 결과를 서버 사유 값으로 사용한다 */
  const confirmationReady = Boolean(!checking && selected && !changed && allowed(selected.kind)) /* confirmationReady 값을 결정할 조건을 비교한다 */
  const confirmationNotice = checking ? '상태 확인 중' : requested && !selected ? reason(requested) /* confirmationNotice 값을 결정할 조건을 비교한다 */
    : changed ? '대상이 바뀌었습니다. 다시 선택하세요.' /* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */
    : selected && !allowed(selected.kind) ? reason(selected.kind) : '' /* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */
  return <section className={unified ? 'node-failover-demo demo-unified' : 'node-failover-demo'} aria-labelledby={dialogId + '-heading'}>{/* 모의 장애 구역을 배치한다 */}
    <div className="demo-heading">{/* 모의 장애 영역을 배치한다 */}
      <h3 id={dialogId + '-heading'} ref={heading} tabIndex={-1}>{unified ? '복구 시연' : '모의 장애'}</h3>{/* 모의 장애 항목 제목을 배치한다 */}
      <button type="button" className="demo-refresh" disabled={sending} /* 모의 장애 작업 버튼을 화면에 배치한다 */
        onClick={() => refreshStatus.current()}>다시 확인</button>{/* 모의 장애에서 클릭할 때 처리할 작업을 연결한다 */}
    </div>{/* 모의 장애 영역을 닫는다 */}
    <div className="inventory-actions demo-actions">{/* 모의 장애 영역을 배치한다 */}
      {unified && serviceButton}{/* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */}
      {(['service', 'ec2'] as const).filter(kind => !unified || kind === 'ec2').map((kind) => <button key={kind} type="button" className="btn btn-outline ops-button" /* 모의 장애 값과 기대값을 비교한다 */
        aria-haspopup="dialog" disabled={sending || isDemoInProgress(activeRun) || (unified && busy)} /* 모의 장애에서 접근성 상태를 보조 기기에 전달한다 */
        data-ready={allowed(kind)} onClick={(event) => confirm(kind, event.currentTarget)}>{/* data-ready를 하위 컴포넌트에 전달한다 */}
        {label(kind)}{/* 라벨을 FailoverDemo 처리에 사용한다 */}
      </button>)}{/* 모의 장애 버튼을 닫는다 */}
    </div>{/* 모의 장애 영역을 닫는다 */}
    {unified && <p className="demo-block subtle">서버 시연은 EC2를 실제로 중지합니다. {manualMode ? '중지 후 EC2 시작을 눌러야 합니다.' : '서버 자동 복구는 모니터링 설정을 따릅니다.'}</p>}{/* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */}
    <p className="demo-block subtle" role="status" hidden={!notice || !!loadError}>{notice}</p>{/* 안내를 문단에 표시한다 */}
    {!notice && !loadError && !sending && !isDemoInProgress(activeRun) && (serviceReason && serviceReason === serverReason /* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */
      ? <p className="demo-block" role="status">{serviceReason}</p> /* 모의 장애 조건이 참일 때 사용할 값을 정한다 */
      : <>{/* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */}
        {serviceReason && <p className="demo-block" role="status"><strong>서비스 중지</strong> · {serviceReason}</p>}{/* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */}
        {serverReason && <p className="demo-block" role="status"><strong>{unified ? '서버 시연' : '서버 중지'}</strong> · {serverReason}</p>}{/* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */}
      </>)}{/* 모의 장애에서 여러 요소를 추가 태그 없이 묶는다 */}
    <p role="alert" className="demo-block subtle" hidden={!submitError && !loadError}>{submitError || loadError}</p>{/* 모의 장애 오류를 보조 기기에도 즉시 알린다 */}
    {sending && <p className="demo-block subtle" role="status">중지 요청 전송 중</p>}{/* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */}
    {!sending && run && (!unified || run.kind === 'ec2') && <FailoverResult key={run.run_id} run={run} />}{/* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */}
    <ConfirmDialog dialog={dialog} className="console-terraform-dialog demo-confirm" danger /* 모의 장애에서 ConfirmDialog을 렌더링한다 */
      titleId={dialogId} title={requested ? label(requested) : '모의 장애'} descriptionId={dialogId + '-description'} /* 제목 ID를 하위 컴포넌트에 전달한다 */
      confirmLabel="시연 시작" disabled={!confirmationReady} onConfirm={launch} onClose={() => { /* confirmLabel 값을 결정할 조건을 비교한다 */
        setRequested(undefined) /* 요청을 새 상태로 갱신한다 */
        setSelected(undefined) /* 선택한을 새 상태로 갱신한다 */
        if (trigger.current?.disabled) heading.current?.focus() /* trigger.current 조건에 따라 모의 장애 처리를 나눈다 */
        else trigger.current?.focus() /* 앞의 조건이 맞지 않을 때 적용할 값을 선택한다 */
      }}>{/* FailoverDemo의 처리 범위를 닫는다 */}
      <div className="demo-confirm-body" id={dialogId + '-description'}>{selected && <>{/* 모의 장애 영역을 배치한다 */}
        <div>{/* 모의 장애 영역을 배치한다 */}
          <FailoverTarget node={selected.target} role={selected.standby ? (selected.replica ? 'Standby' : 'Primary') : undefined} />{/* 모의 장애에서 FailoverTarget을 렌더링한다 */}
          {selected.standby && <FailoverTarget node={selected.standby} role={selected.replica ? 'Primary' : 'Standby'} />}{/* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */}
        </div>{/* 모의 장애 영역을 닫는다 */}
        <p>{selected.kind === 'ec2' /* selected.kind를 문단에 표시한다 */
          ? selected.manual ? 'EC2를 중지합니다. 중지 확인 후 15분 안에 EC2 시작을 누르세요. 시간이 지나도 서버는 자동으로 시작되지 않습니다.' : 'EC2를 중지하고 모니터링 시스템의 자동 복구를 확인합니다.' /* 모의 장애 조건이 참일 때 사용할 값을 정한다 */
          : selected.scope.workload === 'db' /* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */
            ? 'PostgreSQL을 강제 종료하고 Patroni의 복구를 확인합니다.' /* 모의 장애 조건이 참일 때 사용할 값을 정한다 */
            : `${services[selected.scope.workload]} 강제 종료 후 systemd의 재시작을 확인합니다.`}</p>{/* 모의 장애 조건이 거짓일 때 사용할 값을 정한다 */}
        {selected.scope.workload === 'db' && <p className="subtle">진행 중인 DB 연결과 트랜잭션이 끊길 수 있습니다.</p>}{/* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */}
      </>}</div>{/* 모의 장애에서 여러 요소를 추가 태그 없이 묶는다 */}
      <p className="demo-confirm-block" data-ready={confirmationReady} /* 모의 장애 문단을 배치한다 */
        data-checking={!view && !loadError && !busy} role="status">{/* data-checking을 하위 컴포넌트에 전달한다 */}
        {confirmationReady ? <><CircleCheck size={16} aria-hidden="true" />{selected?.manual ? '수동 복구 준비 완료' : '자동 복구 준비 완료'}</> : confirmationNotice}{/* 표시 조건에 맞는 모의 장애 내용만 렌더링한다 */}
      </p>{/* 모의 장애 문단을 닫는다 */}
    </ConfirmDialog>{/* 모의 장애 ConfirmDialog을 닫는다 */}
  </section> /* 모의 장애 구역을 닫는다 */
} /* FailoverDemo의 처리 범위를 닫는다 */
