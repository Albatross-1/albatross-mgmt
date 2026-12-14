import { useEffect, useRef, useState } from 'react'
import {
  recoveryActions, recoveryPath, recoveryReason, recoveryRequest, recoveryRunLabel, recoveryRunMessage,
  saveRecoveryPolicy, submitRecovery,
} from './manualRecovery'
import type { RecoveryAction, RecoveryPolicy, RecoveryTarget } from './manualRecovery'
import { healthPollInterval } from '../../observations/serviceHealth'
import { usePageVisible } from '../../observations/visibility'
import { RotateCw, Wrench, ShieldCheck } from 'lucide-react'
import './recovery.css'

export function useRecoveryQuery<T>(path?: string, scope = path, accept?: (data: T) => boolean) {
  const [result, setResult] = useState<{ scope?: string; path: string; data?: T; error?: string }>()
  const visible = usePageVisible()
  const [revision, setRevision] = useState(0)
  const [settledRevision, setSettledRevision] = useState(0)
  useEffect(() => {
    if (!path || !visible) return
    const controller = new AbortController()
    let timer: number | undefined
    async function poll(url: string) {
      try {
        const data = await recoveryRequest<T>(url, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)]) })
        if (accept && !accept(data)) throw new Error('선택한 VPC의 복구 기록을 확인할 수 없습니다.')
        if (!controller.signal.aborted) setResult({ scope, path: url, data })
      } catch (error) {
        if (!controller.signal.aborted) {
          setResult((previous) => ({ scope, path: url, data: previous?.scope === scope && previous?.path === url ? previous.data : undefined,
            error: error instanceof Error ? error.message : '복구 상태 조회 실패' }))
        }
      }
      if (!controller.signal.aborted) {
        setSettledRevision(revision)
        timer = window.setTimeout(() => void poll(url), healthPollInterval)
      }
    }
    void poll(path)
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [path, scope, revision, visible, accept])
  return {
    data: result?.scope === scope && result?.path === path ? result?.data : undefined,
    error: result?.scope === scope && result?.path === path ? result?.error : undefined,
    refreshing: revision !== settledRevision,
    refresh: () => setRevision((value) => value + 1),
  }
}

export function ManualRecoveryControl({ stackId, vpc, instanceId, name, fallbackAction, servicePolicy }: {
  stackId: string
  vpc: string
  instanceId: string
  name: string
  fallbackAction: RecoveryAction
  servicePolicy: boolean
}) {
  const query = useRecoveryQuery<RecoveryTarget>(recoveryPath(stackId) + '/targets?instance_id=' + encodeURIComponent(instanceId))
  const target = query.data?.vpc === vpc && query.data.instance_id === instanceId ? query.data : undefined
  const [requesting, setRequesting] = useState(false)
  const [error, setError] = useState<string>()
  const requestKey = useRef<{ action: RecoveryAction; key: string }>(null)
  const action = target?.action
  const run = target?.runs[0]
  const policy = servicePolicy ? target?.policy : undefined

  async function runRecovery() {
    if (!action || requesting || !window.confirm(`${name} (${instanceId})에서 ${recoveryActions[action]} 작업을 실행하시겠습니까?`)) return
    setRequesting(true)
    setError(undefined)
    try {
      let request = requestKey.current
      if (request?.action !== action) {
        request = { action, key: crypto.randomUUID() }
        requestKey.current = request
      }
      await submitRecovery(stackId, instanceId, action, request.key)
      requestKey.current = null
      query.refresh()
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '복구 실행을 접수하지 못했습니다.')
      query.refresh()
    } finally {
      setRequesting(false)
    }
  }

  async function togglePolicy(field: 'auto_restart' | 'maintenance') {
    if (!policy || requesting) return
    const updated: RecoveryPolicy = { ...policy, [field]: !policy[field] }
    setRequesting(true)
    setError(undefined)
    try {
      await saveRecoveryPolicy(stackId, instanceId, vpc, updated)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'EC2 복구 설정을 저장하지 못했습니다.')
    } finally {
      query.refresh()
      setRequesting(false)
    }
  }

  const paused = Boolean(policy?.maintenance)
  const busy = requesting || target?.reason === 'deployment_busy'
  const counts = target?.counts
  return (
    <section className={'sr-control' + (paused ? ' is-paused' : '')} aria-label="장애 복구">
      <header><h3>장애 복구</h3>
        {policy && <span className="sr-mode">{paused ? '점검 중' : !policy.auto_restart ? '수동 전용'
          : !policy.automatic_available ? '워커 확인 필요' : '자동 복구 켜짐'}</span>}
      </header>
      {policy && <>
        {paused && <p className="sr-hold"><Wrench size={16} />자동 재시작 보류 중입니다. 수동 복구는 가능합니다.</p>}
        <div className="sr-actions">
          <button type="button" disabled={requesting || (!policy.automatic_available && !policy.auto_restart)}
            aria-pressed={policy.auto_restart} onClick={() => void togglePolicy('auto_restart')}>
            <span className="sr-switch" />자동 재시작 {policy.auto_restart ? '켜짐' : '꺼짐'}
          </button>
          <button type="button" aria-pressed={paused} disabled={requesting}
            onClick={() => void togglePolicy('maintenance')}>
            <Wrench size={14}/>{paused ? '점검 종료' : '점검 시작'}
          </button>
        </div>
      </>}
      <button type="button" className="sr-primary" disabled={busy || !action}
        onClick={() => void runRecovery()}><RotateCw size={15} />{recoveryActions[action ?? fallbackAction]}</button>
      <div role="status" className="sr-message">
        {error ?? query.error ?? (target ? recoveryReason(target.reason) : '복구 가능 여부 확인 중')}
        {policy?.auto_restart && !paused && policy.automatic_available && <p>서비스와 같은 ALB 대상이 연속 2회 응답에 실패하면 자동 복구를 시도합니다. 직접 중지하기 전에 점검을 시작하세요.</p>}
        {policy && !policy.automatic_available && <p>자동 재시작을 지원하는 호스트 워커를 확인하세요.</p>}
      </div>
      {counts && servicePolicy && <div className="sr-counts">
        <span>Albatross 재시작 성공</span><strong>자동 {counts.automatic}회</strong><strong>수동 {counts.manual}회</strong>
      </div>}
      {run && <div className="sr-last">
        {run.status === 'succeeded' && <ShieldCheck size={15}/>}
        <b>{run.status === 'running' || run.status === 'queued' ? '진행 중' : '최근 작업'} · {recoveryRunLabel(run)}</b> · {recoveryRunMessage(run)}
      </div>}
    </section>
  )
}
