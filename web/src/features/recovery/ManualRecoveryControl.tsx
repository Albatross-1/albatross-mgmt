import { useEffect, useRef, useState } from 'react'
import {
  canStartEc2, recoveryActions, recoveryPath, recoveryReason, recoveryRequest, recoveryRunLabel, recoveryRunMessage,
  saveRecoveryPolicy, saveServerMode, submitRecovery,
} from './manualRecovery'
import type { RecoveryAction, RecoveryPolicy, RecoveryTarget } from './manualRecovery'
import { healthPollInterval } from '../../observations/serviceHealth'
import { usePageVisible } from '../../observations/visibility'
import { RotateCw, Wrench, ShieldCheck } from 'lucide-react'
import { DrillPanel } from './DrillPanel'
import { activeDrill, type DrillHistory } from './drills'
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

export function ManualRecoveryControl({ stackId, vpc, instanceId, name, fallbackAction, servicePolicy, renderDemo, blocked = false, demoOnly = false }: {
  renderDemo?: (serviceButton: React.ReactNode, busy: boolean, mode?: string) => React.ReactNode
  blocked?: boolean
  demoOnly?: boolean
  stackId: string
  vpc: string
  instanceId: string
  name: string
  fallbackAction: RecoveryAction
  servicePolicy?: 'web' | 'api' | 'db' | 'db_standby'
}) {
  const query = useRecoveryQuery<RecoveryTarget>(recoveryPath(stackId) + '/targets?instance_id=' + encodeURIComponent(instanceId))
  const target = query.data?.vpc === vpc && query.data.instance_id === instanceId ? query.data : undefined
  const drills = useRecoveryQuery<DrillHistory>(servicePolicy ? recoveryPath(stackId) + '/drills?instance_id=' + encodeURIComponent(instanceId) : undefined)
  const history = drills.data?.vpc === vpc ? drills.data : undefined
  const locked = Boolean(history?.items.some(activeDrill))
  const waiting = history?.items[0]?.status === 'waiting'
  const [requesting, setRequesting] = useState(false)
  const [error, setError] = useState<string>()
  const requestKey = useRef<{ action: RecoveryAction; key: string; demoId?: string }>(null)
  const action = target?.action
  const demoId = target?.manual_demo_id ?? undefined
  const run = target?.runs[0]
  const policy = servicePolicy ? target?.policy : undefined

  async function runRecovery() {
    if (!action || requesting || !window.confirm(`${name} (${instanceId})에서 ${recoveryActions[action]} 작업을 실행하시겠습니까?`)) return
    setRequesting(true)
    setError(undefined)
    try {
      let request = requestKey.current
      if (request?.action !== action || request.demoId !== demoId) {
        request = { action, demoId, key: crypto.randomUUID() }
        requestKey.current = request
      }
      await submitRecovery(stackId, instanceId, action, request.key, demoId)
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

  const mode = target?.server_mode
  const database = servicePolicy === 'db' || servicePolicy === 'db_standby'
  const unit = servicePolicy === 'web' ? 'Nginx' : servicePolicy === 'api' ? 'FastAPI' : 'PostgreSQL'
  async function toggleServer() {
    if (mode !== 'manual' && mode !== 'automatic') return
    const message = mode === 'automatic'
      ? '서버 자동 복구를 끄고 수동 시작을 허용합니다. EC2가 중지되면 직접 시작해야 합니다.'
      : '수동 시작 태그 두 개를 제거하고 모니터링 서버의 자동 복구를 허용합니다.'
    if (!window.confirm(name + ' (' + instanceId + ')\n' + message + '\n서비스 설정은 유지됩니다.')) return
    setRequesting(true)
    setError(undefined)
    try { await saveServerMode(stackId, instanceId, vpc, mode) }
    catch (e) { setError(e instanceof Error ? e.message : '서버 설정을 다시 확인하세요.') }
    finally { query.refresh(); setRequesting(false) }
  }
  const paused = Boolean(policy?.maintenance)
  const busy = requesting || locked || target?.reason === 'deployment_busy'
  const counts = target?.counts
  return (
    <section className={'sr-control' + (paused ? ' is-paused' : '')} aria-label="장애 복구">
      <header><h3>장애 복구</h3>
        {policy && <span className="sr-mode">{paused ? '점검 중' : !policy.auto_restart ? '서비스 수동 전용'
          : !policy.automatic_available ? '워커 확인 필요' : '서비스 자동 복구 켜짐'}</span>}
      </header>
      {policy && <>
        {paused && !locked && <p className="sr-hold"><Wrench size={16} />서비스 자동 복구를 보류합니다. 서버 설정은 유지됩니다.</p>}
        <div className="sr-actions sr-switches">
          <button type="button" disabled={busy || !!blocked || !!query.error || (!policy.automatic_available && !policy.auto_restart)}
            aria-pressed={policy.auto_restart} onClick={() => void togglePolicy('auto_restart')}>
            <span className="sr-switch" />서비스 자동 복구 {policy.auto_restart ? '켜짐' : '꺼짐'}
          </button>
          <button type="button" data-server-policy={mode ?? 'unknown'}
            aria-pressed={mode === 'automatic'} onClick={() => void toggleServer()}
            disabled={busy || waiting || !!blocked || !!query.error || query.refreshing || fallbackAction === 'start_ec2'
              || (mode !== 'automatic' && mode !== 'manual')}>
            <span className="sr-switch" />서버 자동 복구 {mode === 'automatic' ? '켜짐' : mode === 'manual' ? '꺼짐' : mode === 'custom' ? '별도 설정' : '확인 중'}
          </button>
        </div>
        {mode === 'custom' && <p className="sr-message">별도로 설정한 EC2 태그를 유지합니다. 담당자에게 확인하세요.</p>}
        {database && <p className="sr-message">Patroni가 리더를 관리합니다. 서비스 복구는 중지된 멤버를 시작하고 복제 상태를 확인합니다.</p>}
        <div className="sr-actions">
          <button type="button" aria-pressed={paused} disabled={requesting || locked}
            onClick={() => void togglePolicy('maintenance')}>
            <Wrench size={14}/>{paused ? '점검 종료' : '점검 시작'}
          </button>
        </div>
      </>}
      <div className="sr-actions sr-starts">
        <button type="button" className="sr-primary" disabled={busy || !!blocked || !!query.error || !action || action === 'start_ec2'}
          onClick={() => void runRecovery()}><RotateCw size={15}/>{unit} {database ? '복구' : '재시작'}</button>
        <button type="button" className="sr-primary" data-manual-ec2={demoId ?? 'standalone'}
          disabled={busy || query.refreshing || !!query.error || !canStartEc2(target, blocked, demoOnly)}
          onClick={() => void runRecovery()}><RotateCw size={15}/>EC2 시작</button>
      </div>
      <div role="status" className="sr-message">
        {error ?? query.error ?? (target ? recoveryReason(target.reason) : '복구 가능 여부 확인 중')}
        {demoId && target?.manual_until && <p>시연 기록에 연결하려면 {new Date(target.manual_until).toLocaleTimeString('ko-KR', { timeZone: 'Asia/Seoul', hour12: false })} KST 전에 EC2 시작을 누르세요.</p>}
        {!demoId && policy?.auto_restart && !database && !paused && !waiting && policy.automatic_available && <p>서비스와 같은 ALB 대상이 연속 2회 응답에 실패하면 자동 복구를 시도합니다. 직접 중지하기 전에 점검을 시작하세요.</p>}
        {policy && !policy.automatic_available && <p>자동 재시작을 지원하는 호스트 워커를 확인하세요.</p>}
      </div>
      {counts && servicePolicy && <div className="sr-counts">
        <span>서비스 복구 성공</span><strong>자동 {counts.automatic}회</strong><strong>수동 {counts.manual}회</strong>
      </div>}
      {target?.server_counts && <div className="sr-counts">
        <span>서버 복구 성공</span><strong>자동 {target.server_counts.automatic}회</strong><strong>수동 {target.server_counts.manual}회</strong>
      </div>}
      {run && <div className="sr-last">
        {run.status === 'succeeded' && <ShieldCheck size={15}/>}
        <b>{run.status === 'running' || run.status === 'queued' ? '진행 중' : '최근 작업'} · {recoveryRunLabel(run)}</b> · {recoveryRunMessage(run)}
      </div>}
      {servicePolicy && <DrillPanel stack={stackId} vpc={vpc} instance={instanceId} name={name}
        role={servicePolicy} renderDemo={renderDemo && ((button, pending) => renderDemo(button, pending || busy || !!query.error || !!blocked, mode ?? undefined))} policy={policy}
        disabled={busy || !!blocked || !!query.error || target?.reason !== 'already_healthy' || !history}
        error={drills.error} items={history?.items ?? []} count={history?.count ?? 0}
        refresh={() => { drills.refresh(); query.refresh() }}/>}
    </section>
  )
}
