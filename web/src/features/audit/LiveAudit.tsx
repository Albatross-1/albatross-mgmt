import { Activity, ChevronDown, FileText, GitBranch, ListChecks, LoaderCircle, Play, RefreshCw } from 'lucide-react' /* CCE 점검에 쓸 아이콘을 선택한다 */
import { useEffect, useLayoutEffect, useState } from 'react' /* CCE 점검에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { LoadingRows } from '../../components/PanelLoading' /* CCE 점검에 필요한 PanelLoading 모듈을 불러온다 */
import { RecordPager } from '../../components/RecordPager' /* CCE 점검에 필요한 RecordPager 모듈을 불러온다 */
import { paginate } from '../../components/pagination' /* CCE 점검에 필요한 pagination 모듈을 불러온다 */
import { useAuditRuns } from './AuditRunsProvider' /* CCE 점검에 필요한 AuditRunsProvider 모듈을 불러온다 */
import { auditStages as stages } from './auditBatch' /* CCE 점검에 필요한 auditBatch 모듈을 불러온다 */
import { AuditCheckList, AuditScopeTags } from './AuditCheckPlan' /* CCE 점검에 필요한 AuditCheckPlan 모듈을 불러온다 */
import { auditScopeLabel, catalogHasChecks, pendingRun, selectedCceScopes, syncCatalog, useAuditCatalog } from './auditApi' /* CCE 점검에 필요한 auditApi 모듈을 불러온다 */
import type { AuditRun, AuditScope, ScanScope } from './auditApi' /* auditApi에서 타입 정보만 가져온다 */
import { healthForVpc, useServiceHealth } from '../../observations/serviceHealth' /* CCE 점검에 필요한 serviceHealth 모듈을 불러온다 */
import { fetchAwsInventory } from '../../observations/awsInventory' /* CCE 점검에 필요한 awsInventory 모듈을 불러온다 */
import { startPolling } from '../../observations/polling' /* CCE 점검에 필요한 polling 모듈을 불러온다 */
import type { ManagedStack } from '../stacks/stackScope' /* stackScope에서 타입 정보만 가져온다 */
import { auditTargetsForScope, repositoryForScope, repositoryScopes, unavailableSources } from './auditTargets.ts' /* CCE 점검에 필요한 auditTargets.ts 모듈을 불러온다 */
import { formatDateTime } from '../../utils/time' /* CCE 점검에 필요한 time 모듈을 불러온다 */
import { StatusMark } from '../../components/visuals' /* CCE 점검에 필요한 visuals 모듈을 불러온다 */
import type { Tone } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */
import './liveAudit.css' /* CCE 점검 화면에 liveAudit.css 스타일을 적용한다 */

const targetsPerPage = 6 /* CCE 점검의 targetsPerPage를 정한다 */
const runsPerPage = 5 /* CCE 점검의 runsPerPage를 정한다 */

const states = { /* CCE 점검의 states을 정한다 */
  queued: { label: '대기', tone: 'muted' }, /* 대기 값에 표시할 문구를 연결한다 */
  running: { label: '실행 중', tone: 'blue' }, /* 실행 중인 값에 표시할 문구를 연결한다 */
  succeeded: { label: '보고서 저장', tone: 'good' }, /* succeeded 값에 표시할 문구를 연결한다 */
  failed: { label: '실행 오류', tone: 'bad' }, /* 실패 값에 표시할 문구를 연결한다 */
} satisfies Record<AuditRun['state'], { label: string; tone: Tone }> /* CCE 점검의 처리 단계를 마친다 */

export function LiveAudit({ stackSelector, stack, nodeId, initialScope = 'auto', onReport }: { /* CCE 점검의 LiveAudit을 화면에 구성한다 */
  stackSelector?: ReactNode; stack?: ManagedStack; nodeId?: string; initialScope?: AuditScope; onReport: (nodeId: string) => void /* 스택 선택자 항목에 대응하는 값을 지정한다 */
}) { /* LiveAudit의 처리 단계를 마친다 */
  const { catalog, error: catalogError, syncing, syncError, reload: reloadCatalog } = useAuditCatalog(true, true) /* CCE 점검에서 카탈로그를 관리할 훅을 호출한다 */
  const [operation, setOperation] = useState<'sync' | 'scan'>() /* operation을 화면 상태로 두고 갱신 함수를 받는다 */
  const [error, setError] = useState<string>() /* 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const [branchDraft, setBranchDraft] = useState<string>() /* branchDraft을 화면 상태로 두고 갱신 함수를 받는다 */
  const [picked, setSelected] = useState<string[]>(nodeId ? [nodeId] : []) /* picked를 화면 상태로 두고 갱신 함수를 받는다 */
  const [scope, setScope] = useState<ScanScope>(initialScope === 'fastapi' ? 'auto' : initialScope) /* 범위를 화면 상태로 두고 갱신 함수를 받는다 */
  const jobs = useAuditRuns() /* CCE 점검에서 작업 목록을 관리할 훅을 호출한다 */
  const [targetPage, setTargetPage] = useState<number>() /* 대상 페이지를 화면 상태로 두고 갱신 함수를 받는다 */
  const [runPage, setRunPage] = useState(0) /* 실행 페이지를 화면 상태로 두고 갱신 함수를 받는다 */
  const { servicesByNode, error: serviceError } = healthForVpc(useServiceHealth(Boolean(catalog?.targets.length), stack?.stack_id), stack?.vpc_id ?? undefined) /* healthForVpc 호출 결과를 servicesByNode 값으로 사용한다 */
  const serviceScope = scope === 'nginx' || scope === 'postgresql' /* 서비스 범위 값을 결정할 조건을 비교한다 */
  const [inventory, setInventory] = useState<{ roles: Map<string, string>; error?: true }>() /* 인벤토리를 화면 상태로 두고 갱신 함수를 받는다 */
  const stackId = stack?.stack_id /* CCE 점검의 스택 ID를 정한다 */
  const vpcId = stack?.vpc_id
  const needsVpc = Boolean(stack?.vpc_mode === 'new' && !vpcId && catalog && !catalog.targets.length) // 점검 대상이 있는 스택은 VPC 정보가 늦어도 목록을 유지한다.

  useEffect(() => { /* CCE 점검 상태와 외부 동작을 동기화한다 */
    if (!serviceScope || !stackId || needsVpc) return /* CCE 점검의 스택 식별자 조건을 검사한다 */
    return startPolling(async (signal) => { /* startPolling 호출 결과를 반환한다 */
      try { /* CCE 점검 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const next = await fetchAwsInventory(AbortSignal.any([signal, AbortSignal.timeout(15_000)]), stackId) /* 비동기 작업을 마친 뒤 다음을 받는다 */
        if (signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
        if ((next.stack_id && next.stack_id !== stackId) || (vpcId && next.vpc?.id !== vpcId)) { /* CCE 점검의 VPC 식별자 조건을 검사한다 */
          setInventory((previous) => ({ roles: previous?.roles ?? new Map(), error: true })) /* 인벤토리를 새 상태로 갱신한다 */
          return 15_000 /* 15_000를 호출부에 반환한다 */
        } /* LiveAudit의 처리 범위를 닫는다 */
        setInventory({ roles: new Map(next.instances.flatMap(({ id, role }) => role ? [[id, role]] : [])) }) /* 인벤토리를 새 상태로 갱신한다 */
        return 30_000 /* 30_000를 호출부에 반환한다 */
      } catch { /* CCE 점검에서 처리 중 발생한 오류를 받아 처리한다 */
        if (signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
        setInventory((previous) => ({ roles: previous?.roles ?? new Map(), error: true })) /* 인벤토리를 새 상태로 갱신한다 */
        return 15_000 /* 15_000를 호출부에 반환한다 */
      } /* LiveAudit의 처리 범위를 닫는다 */
    }).stop /* LiveAudit의 처리 단계를 마친다 */
  }, [serviceScope, stackId, vpcId, needsVpc]) /* CCE 점검에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* CCE 점검 상태와 외부 동작을 동기화한다 */
    if (catalog) setSelected((previous) => previous.filter((id) => catalog.targets.some((target) => target.id === id))) /* 카탈로그 값이 비교 기준과 일치하는지 확인한다 */
  }, [catalog]) /* CCE 점검에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const runs = jobs.runs ?? [] /* CCE 점검의 실행 목록을 정한다 */
  const latestByNode = new Map<string, AuditRun>() /* latestByNode 항목을 키별로 관리한다 */
  for (const run of runs) { /* CCE 점검에서 실행을 하나씩 처리한다 */
    if (!latestByNode.has(run.node_id)) latestByNode.set(run.node_id, run) /* latestByNode.has 조건이 성립하지 않는 경우를 처리한다 */
  } /* LiveAudit의 처리 범위를 닫는다 */
  const latestRuns = [...latestByNode.values()] /* CCE 점검의 최근 실행 목록을 정한다 */
  const { resultFocus, clearResultFocus } = jobs /* CCE 점검의 resultFocus을 정한다 */
  const focusIndex = resultFocus?.runId ? latestRuns.findIndex((run) => run.id === resultFocus.runId) : -1 /* focusIndex 값을 결정할 조건을 비교한다 */
  const focusedPage = focusIndex >= 0 ? Math.floor(focusIndex / runsPerPage) : undefined /* focusedPage 값을 결정할 조건을 비교한다 */
  const pagedRuns = paginate(latestRuns, focusedPage ?? runPage, runsPerPage) /* paginate 호출 결과를 pagedRuns 값으로 사용한다 */

  useLayoutEffect(() => { /* CCE 점검 상태와 외부 동작을 동기화한다 */
    if (!resultFocus || (resultFocus.runId && !jobs.runs && !jobs.error)) return /* resultFocus 조건이 성립하지 않는 경우를 처리한다 */
    const row = focusIndex >= 0 && document.getElementById('audit-run-' + resultFocus.runId) /* 행 값을 결정할 조건을 비교한다 */
    const target = row || document.getElementById('live-job-title') /* 대상 값을 결정할 조건을 비교한다 */
    target?.focus({ preventScroll: true }) /* 대상을 LiveAudit 처리에 사용한다 */
    target?.scrollIntoView({ block: 'center' }) /* 대상을 LiveAudit 처리에 사용한다 */
    if (focusedPage !== undefined) setRunPage(focusedPage) /* focusedPage 값이 있는지 확인한다 */
    clearResultFocus() /* CCE 점검에서 clearResultFocus을 호출한다 */
  }, [resultFocus, focusIndex, focusedPage, jobs.runs, jobs.error, clearResultFocus]) /* CCE 점검에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const completedNodes = new Set(runs.filter(({ state }) => state === 'succeeded').map(({ node_id }) => node_id)) /* 완료 노드 목록 항목의 중복을 없앤다 */
  const busyNodes = new Set(runs.filter(pendingRun).map((run) => run.node_id)) /* 작업 진행 여부 노드 목록 항목의 중복을 없앤다 */
  const targets = catalog?.targets ?? [] /* CCE 점검의 대상 목록을 정한다 */
  const roles = inventory?.roles ?? new Map<string, string>() /* 역할 목록 항목을 키별로 관리한다 */
  const visibleTargets = auditTargetsForScope(targets, scope, roles, servicesByNode) /* auditTargetsForScope 호출 결과를 표시 여부 대상 목록 값으로 사용한다 */
  const visibleIds = new Set(visibleTargets.map(({ id }) => id)) /* 표시 여부 ID 목록 항목의 중복을 없앤다 */
  const selected = picked.filter((id) => visibleIds.has(id)) /* 선택한 조건에 맞는 항목만 남긴다 */
  const selectedIds = new Set(selected) /* 선택한 ID 목록 항목의 중복을 없앤다 */
  const selectionBlocked = selected.some((id) => busyNodes.has(id)) /* selectionBlocked 조건을 만족하는 항목을 찾는다 */
  const targetIndex = nodeId ? visibleTargets.findIndex(({ id }) => id === nodeId) : -1 /* 대상 순번 값을 결정할 조건을 비교한다 */
  const pagedTargets = paginate(visibleTargets, targetPage ?? Math.floor(Math.max(0, targetIndex) / targetsPerPage), targetsPerPage) /* paginate 호출 결과를 pagedTargets 값으로 사용한다 */
  const available = visibleTargets.filter(({ id }) => !busyNodes.has(id)).map(({ id }) => id) /* 가용 조건에 맞는 항목만 남긴다 */
  const clearSelection = selected.length > 0 && available.every((id) => selectedIds.has(id)) /* clearSelection 값을 결정할 조건을 비교한다 */
  const missingNode = !needsVpc && nodeId && catalog && !catalog.targets.some(({ id }) => id === nodeId) /* 누락된 노드 조건을 만족하는 항목을 찾는다 */
  const validScope = scope === 'auto' || Boolean(catalog?.scopes?.some(({ id }) => id === scope)) /* 유효한 범위 조건을 만족하는 항목을 찾는다 */
  const unavailable = unavailableSources(catalog?.repositories ?? [], scope)
  const scopeAvailable = validScope && !syncError && !unavailable.length && catalogHasChecks(catalog, scope)
  const emptyScope = validScope && catalog?.checks?.some((check) => scope === 'auto' || check.scope === scope) === false /* 비어 있는 범위 조건을 만족하는 항목을 찾는다 */
  const repositories = catalog?.repositories ?? [] /* CCE 점검의 repositories을 정한다 */
  const repository = repositoryForScope(repositories, scope) /* repositoryForScope 호출 결과를 저장소 값으로 사용한다 */
  const branches = repository?.branches ?? [] /* CCE 점검의 브랜치 목록을 정한다 */
  const source = repository?.source /* CCE 점검의 원본을 정한다 */
  const revision = source?.revision ?? (repository ? undefined : catalog?.revision) /* 조건에 맞춰 리비전을 선택한다 */
  const branchChoice = branchDraft ?? source?.branch ?? '' /* CCE 점검의 branchChoice를 정한다 */
  const branch = branches.includes(branchChoice) ? branchChoice : '' /* 조건에 맞춰 브랜치를 선택한다 */
  const busy = syncing || Boolean(operation) /* 작업 진행 여부 값을 결정할 조건을 비교한다 */
  const waitingForCatalog = !catalog && !catalogError && !syncError /* waitingForCatalog 값을 결정할 조건을 비교한다 */
  const waitingForRoles = Boolean(targets.length && serviceScope && stackId && !inventory && !visibleTargets.length) /* waitingForRoles 값을 결정할 조건을 비교한다 */
  const repositoryUnavailable = repository?.branch_status === 'unavailable' /* repositoryUnavailable 값을 결정할 조건을 비교한다 */
  const emptyBranch = source && repository.branch_status === 'ready' && /* 비어 있는 브랜치 값을 결정할 조건을 비교한다 */
    catalog?.checks?.some((check) => check.scope === repositoryScopes[repository.id] && Boolean(check.script)) === false /* CCE 점검 값과 기대값을 비교한다 */

  let sourceStatus = catalogError ? '점검 설정 조회 실패' : '점검 설정 조회 중' /* 조건에 맞춰 원본 상태를 선택한다 */
  if (catalog) { /* 카탈로그 조건에 따라 CCE 점검 처리를 나눈다 */
    if (repositoryUnavailable) sourceStatus = source ? '저장소 조회 실패 · 마지막 적용 버전 표시' : '저장소 조회 실패' /* repositoryUnavailable 조건에 따라 CCE 점검 처리를 나눈다 */
    else if (source) sourceStatus = '동기화 완료' /* 원본 조건에 따라 CCE 점검 처리를 나눈다 */
    else if (repository) sourceStatus = '적용한 브랜치 없음' /* 저장소 조건에 따라 CCE 점검 처리를 나눈다 */
    else sourceStatus = catalog.ready ? '기본 점검 준비됨' : '동기화 필요' /* 앞의 조건이 맞지 않을 때 적용할 값을 선택한다 */
  } /* LiveAudit의 처리 범위를 닫는다 */

  const sourceTone: Tone = catalogError || syncError || repositoryUnavailable ? 'bad' /* 원본 상태 색상 값을 결정할 조건을 비교한다 */
    : syncing || operation === 'sync' ? 'blue' /* CCE 점검 조건이 거짓일 때 사용할 값을 정한다 */
      : source || (!repository && catalog?.ready) ? 'good' : 'muted' /* CCE 점검 조건이 거짓일 때 사용할 값을 정한다 */
  const sourceLabel = syncing ? 'main 브랜치 확인 중' /* 조건에 맞춰 원본 라벨을 선택한다 */
    : operation === 'sync' ? '동기화 중' /* CCE 점검 조건이 거짓일 때 사용할 값을 정한다 */
      : syncError ? '스크립트 동기화 실패' : sourceStatus /* CCE 점검 조건이 거짓일 때 사용할 값을 정한다 */

  const instanceIds = new Map(visibleTargets.map(({ id, instance_id }) => [id, instance_id])) /* 인스턴스 ID 목록 항목을 키별로 관리한다 */
  function targetScopes(id: string) { /* ID를 받아 CCE 점검의 targetScopes 작업을 처리한다 */
    const instanceId = instanceIds.get(id) /* get 호출 결과를 인스턴스 ID 값으로 사용한다 */
    const names = ((instanceId && servicesByNode.get(instanceId)) || servicesByNode.get(id) || []).filter(({ kind }) => kind === 'service').map(({ name }) => name) /* 이름 목록 조건에 맞는 항목만 남긴다 */
    return selectedCceScopes(scope, names) /* selectedCceScopes 호출 결과를 반환한다 */
  } /* targetScopes의 처리 범위를 닫는다 */

  const plannedScopes = new Set(selected.flatMap(targetScopes)) /* plannedScopes 항목의 중복을 없앤다 */
  const plannedChecks = (catalog?.checks ?? []).filter((check) => selected.length ? plannedScopes.has(check.scope) : scope === 'auto' || check.scope === scope) /* plannedChecks 조건에 맞는 항목만 남긴다 */

  function changeScope(next: ScanScope) { /* 다음을 받아 CCE 점검의 changeScope 작업을 처리한다 */
    const eligible = new Set(auditTargetsForScope(targets, next, roles, servicesByNode).map(({ id }) => id)) /* eligible 항목의 중복을 없앤다 */
    setSelected((previous) => previous.filter((id) => eligible.has(id) && !busyNodes.has(id))) /* 선택한을 새 상태로 갱신한다 */
    setTargetPage(0) /* 대상 페이지를 새 상태로 갱신한다 */
    if (repositoryForScope(repositories, next)?.id !== repository?.id) setBranchDraft(undefined) /* repositoryForScope 값이 있는지 확인한다 */
    setScope(next) /* 범위를 새 상태로 갱신한다 */
    setError(undefined) /* 오류를 새 상태로 갱신한다 */
  } /* changeScope의 처리 범위를 닫는다 */

  async function sync() { /* CCE 점검에서 sync 작업을 처리한다 */
    setError(undefined) /* 오류를 새 상태로 갱신한다 */
    setOperation('sync') /* Operation을 새 상태로 갱신한다 */
    try { /* CCE 점검 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const applied = await syncCatalog(repository && branch ? { repository: repository.id, branch } : undefined) /* 비동기 작업을 마친 뒤 applied를 받는다 */
      setBranchDraft(undefined) /* BranchDraft을 새 상태로 갱신한다 */
      reloadCatalog(applied) /* CCE 점검에서 reloadCatalog을 호출한다 */
    } catch (failure) { /* CCE 점검에서 처리 중 발생한 오류를 받아 처리한다 */
      setError(failure instanceof Error ? failure.message : '스크립트 동기화에 실패했습니다.') /* 오류를 새 상태로 갱신한다 */
    } finally { /* CCE 점검 성공 여부와 관계없이 마무리한다 */
      setOperation(undefined) /* Operation을 새 상태로 갱신한다 */
    } /* sync의 처리 범위를 닫는다 */
  } /* sync의 처리 범위를 닫는다 */

  async function scan() { /* CCE 점검에서 scan 작업을 처리한다 */
    if (!catalog || !scopeAvailable || !selected.length || selectionBlocked || busy || !jobs.runs) return /* 범위 가용 조건이 성립하지 않는 경우를 처리한다 */
    setError(undefined) /* 오류를 새 상태로 갱신한다 */
    setOperation('scan') /* Operation을 새 상태로 갱신한다 */
    try { /* CCE 점검 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const warning = await jobs.scan(selected, scope, catalog.revision) /* 비동기 작업을 마친 뒤 warning을 받는다 */
      setError(warning) /* 오류를 새 상태로 갱신한다 */
      setRunPage(0) /* 실행 페이지를 새 상태로 갱신한다 */
      setSelected([]) /* 선택한을 새 상태로 갱신한다 */
    } catch (failure) { /* CCE 점검에서 처리 중 발생한 오류를 받아 처리한다 */
      setError(failure instanceof Error ? failure.message : '점검을 요청하지 못했습니다.') /* 오류를 새 상태로 갱신한다 */
    } finally { /* CCE 점검 성공 여부와 관계없이 마무리한다 */
      setOperation(undefined) /* Operation을 새 상태로 갱신한다 */
    } /* scan의 처리 범위를 닫는다 */
  } /* scan의 처리 범위를 닫는다 */

  return ( /* CCE 점검 처리 결과를 호출부에 반환한다 */
    <div className="page console-audit-page">{/* CCE 점검 영역을 배치한다 */}
      <header className="page-heading"><h1 tabIndex={-1}>CCE 점검</h1></header>{/* CCE 점검 머리글을 배치한다 */}
      {stackSelector}{/* 스택 선택자를 화면에 표시한다 */}
      {(error || catalogError || syncError) && <p className="card panel panel-body" role="alert">{error ?? catalogError ?? syncError}</p>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
      <div className="console-audit-grid">{/* CCE 점검 영역을 배치한다 */}
        <div className="panel-stack">{/* CCE 점검 영역을 배치한다 */}
          <section className="card panel cce-panel" aria-labelledby="live-catalog-title">{/* CCE 점검 구역을 배치한다 */}
            <header className="panel-heading cce-heading">{/* CCE 점검 머리글을 배치한다 */}
              <h2 id="live-catalog-title"><GitBranch size={16} aria-hidden="true" />Git 점검 스크립트</h2>{/* CCE 점검의 장식 요소를 화면 읽기 순서에서 뺀다 */}
            </header>{/* CCE 점검 머리글을 닫는다 */}
            {waitingForCatalog ? <div className="panel-body cce-catalog" aria-busy="true">{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
              <LoadingRows label="점검 설정 조회 중" count={3} />{/* CCE 점검에서 LoadingRows을 렌더링한다 */}
            </div> : <div className="panel-body cce-catalog">{/* CCE 점검 영역을 닫는다 */}
              <div className="cce-source">{/* CCE 점검 영역을 배치한다 */}
                <div className="cce-source-info">{/* CCE 점검 영역을 배치한다 */}
                  {revision ? <><strong>{source ? repository.name + ' / ' + source.branch : '관리 앱 기본 점검'}</strong> <code title={revision}>{revision.slice(0, 12)}</code></> /* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */
                    : <span className="subtle">적용 버전 없음</span>}{/* CCE 점검 조건이 거짓일 때 사용할 값을 정한다 */}
                </div>{/* CCE 점검 영역을 닫는다 */}
                <span className={'badge tag ' + sourceTone} role="status">{/* CCE 점검 문구를 배치한다 */}
                  <StatusMark tone={sourceTone} icon={sourceTone === 'blue' ? LoaderCircle : undefined} />{sourceLabel}{/* CCE 점검에서 StatusMark을 렌더링한다 */}
                </span>{/* CCE 점검 문구를 닫는다 */}
                {!busy && !syncError && unavailable.length > 0 && <p className="cce-source-note" role="alert">
                  {unavailable.join(', ')} 버전을 확인하지 못했습니다. 다시 조회하세요.
                </p>}
                {emptyBranch && !busy && !syncError && <p className="cce-source-note subtle">이 브랜치에 실행할 점검 스크립트가 없습니다.</p>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
              </div>{/* CCE 점검 영역을 닫는다 */}
              <div className="cce-catalog-controls">{/* CCE 점검 영역을 배치한다 */}
                {repository && <div className="audit-branch-control">{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                  <label htmlFor="audit-repository">CCE 저장소</label>{/* CCE 점검 입력 안내를 배치한다 */}
                  <span className="select-wrap"><select id="audit-repository" className="form-control" value={repository.id} /* CCE 점검 문구를 배치한다 */
                    disabled={busy} onChange={(event) => { /* CCE 점검에서 조작을 막을 조건을 지정한다 */
                      const choice = repositories.find(({ id }) => id === event.target.value) /* choice 조건을 만족하는 항목을 찾는다 */
                      if (choice) changeScope(repositoryScopes[choice.id]) /* choice 조건에 따라 CCE 점검 처리를 나눈다 */
                    }}>{/* LiveAudit의 처리 범위를 닫는다 */}
                    {repositories.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}{/* repositories을 순서대로 화면에 표시한다 */}
                  </select><ChevronDown size={16} aria-hidden="true" /></span>{/* CCE 점검 선택 목록을 닫는다 */}
                </div>}{/* CCE 점검 영역을 닫는다 */}
                {branches.length > 0 && <div className="audit-branch-control">{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                  <label htmlFor="audit-branch">Git 브랜치</label>{/* CCE 점검 입력 안내를 배치한다 */}
                  <span className="select-wrap"><select id="audit-branch" className="form-control" value={branch} /* CCE 점검 문구를 배치한다 */
                    disabled={busy} onChange={(event) => setBranchDraft(event.target.value)}>{/* CCE 점검에서 조작을 막을 조건을 지정한다 */}
                    <option value="">현재 버전</option>{/* ‘현재 버전’ 선택지를 표시한다 */}
                    {branches.map((name) => <option key={name} value={name}>{name}</option>)}{/* 브랜치 목록을 순서대로 화면에 표시한다 */}
                  </select><ChevronDown size={16} aria-hidden="true" /></span>{/* CCE 점검 선택 목록을 닫는다 */}
                </div>}{/* CCE 점검 영역을 닫는다 */}
                <button className="btn btn-outline ops-button" type="button" disabled={!catalog || busy} onClick={() => void sync()}><RefreshCw size={16} aria-hidden="true" />스크립트 동기화</button>{/* ‘스크립트 동기화’ 버튼을 표시한다 */}
              </div>{/* CCE 점검 영역을 닫는다 */}
            </div>}{/* CCE 점검 영역을 닫는다 */}
          </section>{/* CCE 점검 구역을 닫는다 */}
          <section className="card panel cce-panel" aria-labelledby="live-targets-title">{/* CCE 점검 구역을 배치한다 */}
            <header className="panel-heading cce-heading">{/* CCE 점검 머리글을 배치한다 */}
              <h2 id="live-targets-title"><ListChecks size={16} aria-hidden="true" />점검 대상</h2>{/* ‘점검 대상’ 구역 제목을 표시한다 */}
              {catalog && !needsVpc && <span className="badge tag muted cce-count" role="status">{selected.length} / {visibleTargets.length}대 선택</span>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
            </header>{/* CCE 점검 머리글을 닫는다 */}
            {missingNode && <p className="cce-state subtle" role="status">선택한 노드의 점검 등록을 확인하세요.</p>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
            {waitingForCatalog ? <div className="panel-body cce-target-loading" aria-busy="true">{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
              <LoadingRows label="점검 대상 조회 중" count={targetsPerPage} />{/* CCE 점검에서 LoadingRows을 렌더링한다 */}
            </div> : needsVpc ? (
              <div className="panel-body cce-no-vpc" role="status">
                <strong>연결된 VPC가 없습니다.</strong>
                <p className="subtle">인프라를 구성하면 점검할 서버를 선택할 수 있습니다.</p>
                <a className="btn btn-outline ops-button" href="#overview">운영 현황으로 이동</a>
              </div>
            ) : <>
              {Boolean(catalog?.scopes?.length) && <div className="audit-scope cce-scope">{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                <label htmlFor="audit-scope">점검 범위</label>{/* ‘점검 범위’ 입력 안내를 표시한다 */}
                <span className="select-wrap"><select id="audit-scope" className="form-control" value={scope} disabled={busy} onChange={(event) => { /* CCE 점검 문구를 배치한다 */
                  const next = catalog?.scopes?.find(({ id }) => id === event.target.value) /* 다음 조건을 만족하는 항목을 찾는다 */
                  if (next) changeScope(next.id) /* 다음 조건에 따라 CCE 점검 처리를 나눈다 */
                }}>{/* LiveAudit의 처리 범위를 닫는다 */}
                  {!validScope && <option value={scope} disabled>점검 범위를 다시 선택하세요</option>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                  {catalog?.scopes?.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                </select><ChevronDown size={16} aria-hidden="true" /></span>{/* CCE 점검 선택 목록을 닫는다 */}
              </div>}{/* CCE 점검 영역을 닫는다 */}
              {catalog && scope === 'auto' && <p className="audit-scope-hint subtle">Unix를 기본 점검하고 서버에서 확인한 Nginx·PostgreSQL을 추가로 점검합니다.</p>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
              {visibleTargets.length > 0 && <div className="targets-toolbar cce-target-toolbar">{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                <button className="btn btn-text ops-button" type="button" disabled={!jobs.runs || busy || (!available.length && !selected.length)} /* CCE 점검 작업 버튼을 화면에 배치한다 */
                  onClick={() => setSelected(clearSelection ? [] : available)}>{/* CCE 점검에서 클릭할 때 처리할 작업을 연결한다 */}
                  {clearSelection ? '선택 해제' : '전체 선택'}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                </button>{/* CCE 점검 버튼을 닫는다 */}
                {available.length < visibleTargets.length && <span className="subtle cce-count">진행 중 {visibleTargets.length - available.length}대 제외</span>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
              </div>}{/* CCE 점검 영역을 닫는다 */}
              {visibleTargets.length > 0 ? <>{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                <ul className="targets-list cce-targets" aria-label="등록된 점검 대상">{/* CCE 점검 목록을 배치한다 */}
                  {pagedTargets.items.map((target) => { /* pagedTargets.items을 순서대로 화면에 표시한다 */
                    const checked = selectedIds.has(target.id) /* has 호출 결과를 확인 값으로 사용한다 */
                    const running = busyNodes.has(target.id) /* has 호출 결과를 실행 중인 값으로 사용한다 */
                    return ( /* CCE 점검 처리 결과를 호출부에 반환한다 */
                      <li key={target.id}>{/* CCE 점검 목록 항목을 배치한다 */}
                        <label className={'target-row cce-target' + (checked ? ' checked' : '')}>{/* CCE 점검 입력 안내를 배치한다 */}
                          <input type="checkbox" checked={checked} aria-label={target.name} /* CCE 점검 입력란을 배치한다 */
                            disabled={!jobs.runs || busy || (!checked && running)} /* CCE 점검에서 조작을 막을 조건을 지정한다 */
                            onChange={() => setSelected((previous) => checked ? previous.filter((id) => id !== target.id) : [...previous, target.id])} />{/* CCE 점검에서 입력값이 바뀔 때 상태를 갱신한다 */}
                          <span className="target-id"><strong>{target.name}</strong><small className="mono">{target.id}</small></span>{/* target.name를 문구에 표시한다 */}
                          <span className="cce-target-tags">{/* CCE 점검 문구를 배치한다 */}
                            {(checked || serviceScope) && <AuditScopeTags scopes={targetScopes(target.id)} />}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                            {running && <span className="badge tag blue"><StatusMark tone="blue" />작업 진행 중</span>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                          </span>{/* CCE 점검 문구를 닫는다 */}
                        </label>{/* CCE 점검 입력 안내를 닫는다 */}
                      </li> /* CCE 점검 목록 항목을 닫는다 */
                    ) /* LiveAudit의 인수 구성을 마친다 */
                  })}{/* LiveAudit의 처리 범위를 닫는다 */}
                </ul>{/* CCE 점검 목록을 닫는다 */}
                <RecordPager label="점검 대상" page={pagedTargets.page} pages={pagedTargets.pages} onPage={setTargetPage} />{/* CCE 점검에서 RecordPager을 렌더링한다 */}
              </> : waitingForRoles ? <div className="panel-body" aria-busy="true">{/* CCE 점검에서 여러 요소를 추가 태그 없이 묶는다 */}
                <LoadingRows label="서버 역할 확인 중" count={3} />{/* CCE 점검에서 LoadingRows을 렌더링한다 */}
              </div> : <p className="cce-state subtle" role="status">{!catalog ? '점검 대상을 확인하지 못했습니다.' /* CCE 점검 영역을 닫는다 */
                : !targets.length ? '등록된 점검 대상 없음' /* CCE 점검 조건이 거짓일 때 사용할 값을 정한다 */
                  : inventory?.error && serviceError ? '서버 역할을 확인하지 못했습니다.' /* CCE 점검 조건이 거짓일 때 사용할 값을 정한다 */
                    : '이 범위에 확인된 대상 서버가 없습니다.'}</p>}{/* CCE 점검 조건이 거짓일 때 사용할 값을 정한다 */}
              <AuditCheckList checks={plannedChecks} label={selected.length ? '선택한 서버의 기본 점검 항목' : '동기화된 점검 항목'} />{/* CCE 점검에서 AuditCheckList을 렌더링한다 */}
              <footer className="run-controls cce-run-controls">{/* CCE 점검 바닥글을 배치한다 */}
                {catalog && selected.length > 0 && !jobs.runs && <p className="subtle" role="status">점검 상태를 확인한 뒤 실행할 수 있습니다.</p>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                {selectionBlocked && <p className="subtle" role="status">작업 진행 중인 서버를 선택에서 해제한 뒤 실행하세요.</p>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                {emptyScope && !busy && !syncError && <p className="subtle" role="status">이 범위에 실행할 점검 항목이 없습니다.</p>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                <button className="btn btn-solid ops-button" type="button" disabled={!scopeAvailable || !selected.length || selectionBlocked || busy || !jobs.runs} /* CCE 점검 작업 버튼을 화면에 배치한다 */
                  onClick={() => void scan()}><Play size={16} aria-hidden="true" />점검 실행</button>{/* CCE 점검에서 클릭할 때 처리할 작업을 연결한다 */}
              </footer>{/* CCE 점검 바닥글을 닫는다 */}
            </>}{/* CCE 점검에서 여러 요소를 추가 태그 없이 묶는다 */}
          </section>{/* CCE 점검 구역을 닫는다 */}
        </div>{/* CCE 점검 영역을 닫는다 */}
        <div className="panel-stack">{/* CCE 점검 영역을 배치한다 */}
          <section className="card panel cce-panel" aria-labelledby="live-job-title">{/* CCE 점검 구역을 배치한다 */}
            <header className="panel-heading cce-heading">{/* CCE 점검 머리글을 배치한다 */}
              <h2 id="live-job-title" tabIndex={-1}><Activity size={16} aria-hidden="true" />점검 상태</h2>{/* ‘점검 상태’ 구역 제목을 표시한다 */}
              <button type="button" className="btn btn-text ops-button" disabled={busy} onClick={() => { jobs.reload(); setBranchDraft(undefined); reloadCatalog() }}><RefreshCw size={14} aria-hidden="true" />다시 조회</button>{/* ‘다시 조회’ 버튼을 표시한다 */}
            </header>{/* CCE 점검 머리글을 닫는다 */}
            {jobs.error && <p className="cce-state subtle" role="alert">{jobs.error}</p>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
            {latestRuns.length ? <>{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
              <ul className="cce-runs" aria-label="서버별 최근 점검">{/* CCE 점검 목록을 배치한다 */}
                {pagedRuns.items.map((run) => { /* pagedRuns.items을 순서대로 화면에 표시한다 */
                  const status = states[run.state] /* 지정한 위치에서 상태를 읽는다 */
                  const scopeName = auditScopeLabel(catalog, run.audit_scope) /* auditScopeLabel 호출 결과를 범위 이름 값으로 사용한다 */
                  const task = run.web16_plan_id ? 'WEB-16 적용 및 재점검' : run.kind === 'repair' ? '조치 및 재점검' : scopeName /* 작업 값을 결정할 조건을 비교한다 */
                  return ( /* CCE 점검 처리 결과를 호출부에 반환한다 */
                    <li className="cce-run" key={run.id} id={'audit-run-' + run.id} tabIndex={-1}>{/* CCE 점검 목록 항목을 배치한다 */}
                      <div className="cce-run-heading">{/* CCE 점검 영역을 배치한다 */}
                        <strong>{run.node_name}</strong>{/* run.node_name를 강조 문구에 표시한다 */}
                        <span className={'badge tag ' + status.tone}>{/* CCE 점검 문구를 배치한다 */}
                          <StatusMark tone={status.tone} icon={run.state === 'running' ? LoaderCircle : undefined} />{/* CCE 점검에서 StatusMark을 렌더링한다 */}
                          {run.state === 'queued' && run.queue_position ? '대기 · ' + run.queue_position + '번째'
                            : run.state === 'running' && run.recheck_code ? run.recheck_code + ' 재점검 중'
                            : run.state === 'running' && run.progress ? stages[run.progress.stage] : status.label}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                        </span>{/* CCE 점검 문구를 닫는다 */}
                      </div>{/* CCE 점검 영역을 닫는다 */}
                      <div className="cce-run-meta">{/* CCE 점검 영역을 배치한다 */}
                        <span>{task}</span><time dateTime={run.requested_at}>{formatDateTime(Date.parse(run.requested_at))}</time>{/* 작업을 문구에 표시한다 */}
                      </div>{/* CCE 점검 영역을 닫는다 */}
                      <div className="cce-run-detail">{/* CCE 점검 영역을 배치한다 */}
                        {run.progress && <div className="cce-run-summary">{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                          {run.progress.platform && <span>{run.progress.platform}</span>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                          {run.progress.scopes.length > 0 && <>{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                            <span className="visually-hidden">실행 범위</span>{/* ‘실행 범위’ 문구를 표시한다 */}
                            <AuditScopeTags scopes={run.progress.scopes} />{/* CCE 점검에서 AuditScopeTags을 렌더링한다 */}
                          </>}{/* CCE 점검에서 여러 요소를 추가 태그 없이 묶는다 */}
                          {run.progress.codes.length > 0 && <details className="audit-executed-checks">{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                            <summary>적용 항목 {run.progress.codes.length}개</summary>{/* CCE 점검 펼침 제목을 배치한다 */}
                            <p className="mono subtle">{run.progress.codes.join(' · ')}</p>{/* CCE 점검 문단을 배치한다 */}
                          </details>}{/* CCE 점검 상세 영역을 닫는다 */}
                        </div>}{/* CCE 점검 영역을 닫는다 */}
                        {run.state === 'running' && run.progress && <ol className="console-audit-steps" aria-label="현재 점검 단계">{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                          {Object.entries(stages).map(([step, label]) => <li key={step} aria-current={step === run.progress?.stage ? 'step' : undefined}>{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                            <StatusMark tone={step === run.progress?.stage ? 'blue' : 'muted'} />{label}{/* CCE 점검에서 StatusMark을 렌더링한다 */}
                          </li>)}{/* CCE 점검 목록 항목을 닫는다 */}
                        </ol>}{/* CCE 점검 순서 목록을 닫는다 */}
                        {run.error && <small className="audit-job-error">{run.error}</small>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                      </div>{/* CCE 점검 영역을 닫는다 */}
                      {completedNodes.has(run.node_id) && <button type="button" className="btn btn-text ops-button cce-report-link" onClick={() => onReport(run.node_id)} aria-label={`${run.node_name} 현재 보고서 보기`}><FileText size={16} aria-hidden="true" />보기</button>}{/* 표시 조건에 맞는 CCE 점검 내용만 렌더링한다 */}
                    </li> /* CCE 점검 목록 항목을 닫는다 */
                  ) /* LiveAudit의 인수 구성을 마친다 */
                })}{/* LiveAudit의 처리 범위를 닫는다 */}
              </ul>{/* CCE 점검 목록을 닫는다 */}
              <RecordPager label="점검 상태" page={pagedRuns.page} pages={pagedRuns.pages} onPage={setRunPage} />{/* CCE 점검에서 RecordPager을 렌더링한다 */}
            </> : !jobs.error && (jobs.runs ? <p className="cce-state subtle">실행한 점검 없음</p> /* CCE 점검에서 여러 요소를 추가 태그 없이 묶는다 */
              : <div className="panel-body cce-runs-loading" aria-busy="true"><LoadingRows label="점검 상태 조회 중" count={runsPerPage} /></div>)}{/* CCE 점검 조건이 거짓일 때 사용할 값을 정한다 */}
          </section>{/* CCE 점검 구역을 닫는다 */}
        </div>{/* CCE 점검 영역을 닫는다 */}
      </div>{/* CCE 점검 영역을 닫는다 */}
    </div> /* CCE 점검 영역을 닫는다 */
  ) /* LiveAudit의 인수 구성을 마친다 */
} /* LiveAudit의 처리 범위를 닫는다 */
