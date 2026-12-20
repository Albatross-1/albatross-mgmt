import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react' /* 점검 진행 상태에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { navigate } from '../../AppShell' /* 점검 진행 상태에 필요한 AppShell 모듈을 불러온다 */
import { idleRefreshMs, startPolling } from '../../observations/polling' /* 점검 진행 상태에 필요한 polling 모듈을 불러온다 */
import { useOperationToasts } from '../../shared/operationToasts' /* 점검 진행 상태에 필요한 operationToasts 모듈을 불러온다 */
import { getAuditRuns, pendingRun, scanRequest } from './auditApi' /* 점검 진행 상태에 필요한 auditApi 모듈을 불러온다 */
import type { AuditRun, ScanScope } from './auditApi' /* auditApi에서 타입 정보만 가져온다 */
import { batchNotice, beginBatch, submitScans, updateBatch } from './auditBatch' /* 점검 진행 상태에 필요한 auditBatch 모듈을 불러온다 */
import type { AuditBatch } from './auditBatch' /* auditBatch에서 타입 정보만 가져온다 */

type Jobs = { /* 점검 진행 상태에서 사용할 Jobs 타입을 정의한다 */
  runs?: AuditRun[] /* 실행 목록 항목에 대응하는 값을 지정한다 */
  error?: string /* 오류 항목에 대응하는 값을 지정한다 */
  reload: () => void /* reload 호출에 필요한 인수를 정한다 */
  followReport: (node: string, report: string) => void /* followReport 호출에 필요한 인수를 정한다 */
  resultFocus?: { runId?: string } /* resultFocus 항목에 대응하는 값을 지정한다 */
  clearResultFocus: () => void /* clearResultFocus 호출에 필요한 인수를 정한다 */
  scan: (ids: string[], scope: ScanScope, revision: string) => Promise<string | undefined> /* scan 호출에 필요한 인수를 정한다 */
  track: (runs: AuditRun[], total?: number) => void /* track 호출에 필요한 인수를 정한다 */
} /* Jobs의 처리 범위를 닫는다 */
const Runs = createContext<Jobs | null>(null) /* 점검 진행 상태의 실행 목록을 정한다 */

export function useAuditRuns() { /* 점검 진행 상태에서 점검 실행 목록을 관리한다 */
  const jobs = useContext(Runs) /* 점검 진행 상태에서 작업 목록을 관리할 훅을 호출한다 */
  if (!jobs) throw new Error('AuditRunsProvider is missing') /* 작업 목록 조건이 성립하지 않는 경우를 처리한다 */
  return jobs /* 작업 목록을 호출부에 반환한다 */
} /* useAuditRuns의 처리 범위를 닫는다 */

// One scoped list serves CCE, reports and all in-flight user submissions.
// Navigation keeps active submissions alive. Changing the stack unmounts this provider.
export function AuditRunsProvider({ active, children }: { active: boolean; children: ReactNode }) { /* 점검 진행 상태의 AuditRunsProvider을 화면에 구성한다 */
  const notify = useOperationToasts() /* 점검 진행 상태에서 notify를 관리할 훅을 호출한다 */
  const batches = useRef(new Map<string, AuditBatch>()) /* 렌더링 사이에 batches을 보관할 참조를 만든다 */
  const mounted = useRef(false) /* 렌더링 사이에 mounted를 보관할 참조를 만든다 */
  const reportUpdates = useRef(new Map<string, { source: string; until: number }>()) /* 렌더링 사이에 reportUpdates을 보관할 참조를 만든다 */
  const [tracking, setTracking] = useState(false) /* tracking을 화면 상태로 두고 갱신 함수를 받는다 */
  const [state, setState] = useState<Pick<Jobs, 'runs' | 'error'>>({}) /* 상태를 화면 상태로 두고 갱신 함수를 받는다 */
  const [refresh, setRefresh] = useState(0) /* refresh을 화면 상태로 두고 갱신 함수를 받는다 */
  const [resultFocus, setResultFocus] = useState<Jobs['resultFocus']>() /* resultFocus을 화면 상태로 두고 갱신 함수를 받는다 */
  const clearResultFocus = useCallback(() => setResultFocus(undefined), []) /* clearResultFocus 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
  const [followingReport, setFollowingReport] = useState(false) /* followingReport을 화면 상태로 두고 갱신 함수를 받는다 */
  const enabled = active || tracking || followingReport /* 사용 여부 값을 결정할 조건을 비교한다 */
  const reload = useCallback(() => setRefresh((value) => value + 1), []) /* reload 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */

  const followReport = useCallback((node: string, source: string) => { /* followReport 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
    if (!mounted.current) return /* mounted.current 조건이 성립하지 않는 경우를 처리한다 */
    reportUpdates.current.set(node, { source, until: Date.now() + 20_000 }) /* reportUpdates.current을 저장한다 */
    setFollowingReport(true) /* FollowingReport을 새 상태로 갱신한다 */
    reload() /* 점검 진행 상태에서 reload를 호출한다 */
  }, [reload]) /* 점검 진행 상태에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useLayoutEffect(() => { /* 점검 진행 상태 상태와 외부 동작을 동기화한다 */
    mounted.current = true /* mounted.current을 참으로 설정한다 */
    return () => { mounted.current = false } /* 점검 진행 상태 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
  }, []) /* 점검 진행 상태에서 같은 작업을 매번 다시 만들지 않는다 */

  const publish = useCallback((batch: AuditBatch, delayed = false) => { /* publish 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
    const notice = batchNotice(batch, delayed) /* batchNotice 호출 결과를 안내 값으로 사용한다 */
    if (notice.status === 'pending') batches.current.set(batch.id, batch) /* notice.status 값이 비교 기준과 일치하는지 확인한다 */
    else batches.current.delete(batch.id) /* 앞의 조건이 맞지 않을 때 적용할 값을 선택한다 */
    notify({ ...notice, onDetails: notice.status === 'error' ? () => { /* 점검 진행 상태에서 notify를 호출한다 */
      const failed = batch.jobs.find(({ run }) => run.state === 'failed')?.run /* 실패 조건을 만족하는 항목을 찾는다 */
      setResultFocus({ runId: failed?.id }) /* ResultFocus을 새 상태로 갱신한다 */
      navigate('audit') /* 점검 진행 상태에서 navigate를 호출한다 */
    } : undefined }) /* AuditRunsProvider의 처리 단계를 마친다 */
  }, [notify]) /* 점검 진행 상태에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 점검 진행 상태 상태와 외부 동작을 동기화한다 */
    if (!enabled) { /* 사용 여부 조건이 성립하지 않는 경우를 처리한다 */
      setState({}) /* 상태를 새 상태로 갱신한다 */
      return /* 점검 진행 상태 처리를 여기서 끝낸다 */
    } /* AuditRunsProvider의 처리 범위를 닫는다 */
    return startPolling(async (signal) => { /* startPolling 호출 결과를 반환한다 */
      let runs: AuditRun[] /* let을 AuditRunsProvider 처리에 사용한다 */
      const updates = reportUpdates.current /* 점검 진행 상태의 updates을 정한다 */
      for (const [node, { until }] of updates) if (until <= Date.now()) updates.delete(node) /* 점검 진행 상태에서 [node, { until }]를 하나씩 처리한다 */
      try { /* 점검 진행 상태 작업 중 발생할 예외를 이 범위에서 처리한다 */
        runs = await getAuditRuns(AbortSignal.any([signal, AbortSignal.timeout(15_000)])) /* 비동기 작업을 마친 뒤 실행 목록을 받는다 */
      } catch (error) { /* 점검 진행 상태에서 처리 중 발생한 오류를 받아 처리한다 */
        if (signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
        setState((previous) => ({ ...previous, error: error instanceof Error ? error.message : '점검 상태를 조회하지 못했습니다.' })) /* 상태를 새 상태로 갱신한다 */
        for (const batch of batches.current.values()) publish(batch, true) /* 점검 진행 상태에서 batch을 하나씩 처리한다 */
        setFollowingReport(updates.size > 0) /* FollowingReport을 새 상태로 갱신한다 */
        return batches.current.size || updates.size ? 5_000 : idleRefreshMs /* 점검 진행 상태 처리 결과를 호출부에 반환한다 */
      } /* AuditRunsProvider의 처리 범위를 닫는다 */
      if (signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
      setState({ runs }) /* 상태를 새 상태로 갱신한다 */
      if (batches.current.size) { /* batches.current.size 조건에 따라 점검 진행 상태 처리를 나눈다 */
        const byId = new Map(runs.map((run) => [run.id, run])) /* byId 항목을 키별로 관리한다 */
        for (const batch of batches.current.values()) publish(updateBatch(batch, byId)) /* 점검 진행 상태에서 batch을 하나씩 처리한다 */
        setTracking(batches.current.size > 0) /* Tracking을 새 상태로 갱신한다 */
      } /* AuditRunsProvider의 처리 범위를 닫는다 */
      for (const [node, { source }] of updates) { /* 점검 진행 상태에서 [node, { source }]를 하나씩 처리한다 */
        const latest = runs.find((run) => run.node_id === node) /* 최근 조건을 만족하는 항목을 찾는다 */
        if (latest?.state === 'succeeded' && latest.id !== source) updates.delete(node) /* 최근 값이 비교 기준과 일치하는지 확인한다 */
      } /* AuditRunsProvider의 처리 범위를 닫는다 */
      setFollowingReport(updates.size > 0) /* FollowingReport을 새 상태로 갱신한다 */
      return batches.current.size || updates.size || runs.some(pendingRun) ? 2_000 : idleRefreshMs /* 점검 진행 상태 처리 결과를 호출부에 반환한다 */
    }).stop /* AuditRunsProvider의 처리 단계를 마친다 */
  }, [enabled, refresh, publish]) /* 점검 진행 상태에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  function track(accepted: AuditRun[], total = accepted.length) { /* 접수, 합계를 받아 점검 진행 상태의 track 작업을 처리한다 */
    if (!mounted.current || !accepted.length) return /* mounted.current 조건이 성립하지 않는 경우를 처리한다 */
    publish(beginBatch(accepted, total)) /* 점검 진행 상태에서 publish을 호출한다 */
    setTracking(batches.current.size > 0) /* Tracking을 새 상태로 갱신한다 */
    const ids = new Set(accepted.map(({ id }) => id)) /* ID 목록 항목의 중복을 없앤다 */
    setState(({ runs }) => ({ runs: [...accepted, ...(runs ?? []).filter(({ id }) => !ids.has(id))] })) /* 상태를 새 상태로 갱신한다 */
    reload() /* 점검 진행 상태에서 reload를 호출한다 */
  } /* track의 처리 범위를 닫는다 */

  async function scan(ids: string[], scope: ScanScope, revision: string) { /* ID 목록, 범위를 받아 점검 진행 상태의 scan 작업을 처리한다 */
    const result = await submitScans(ids, scanRequest(scope, () => mounted.current, revision)) /* 비동기 작업을 마친 뒤 결과를 받는다 */
    track(result.accepted, result.total) /* 점검 진행 상태에서 track을 호출한다 */
    return result.error /* result.error을 호출부에 반환한다 */
  } /* scan의 처리 범위를 닫는다 */

  return <Runs.Provider value={{ ...state, reload, scan, track, followReport, resultFocus, clearResultFocus }}>{children}</Runs.Provider> /* 점검 진행 상태에서 Runs.Provider을 렌더링한다 */
} /* AuditRunsProvider의 처리 범위를 닫는다 */
