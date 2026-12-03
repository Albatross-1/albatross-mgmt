import { Check, Clock3, SkipForward, Unplug, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { ResourceMark } from './visuals'
import { currentOperationRuns, emptyOperationRunState, latestOperationSteps, operationRunPollInterval, pollOperationRuns } from './operationRuns'
import type { OperationEvent, OperationRun, OperationRunState } from './operationRuns'
import { formatTime } from './time'

const formatOperationDateTime = new Intl.DateTimeFormat('ko-KR', {
  dateStyle: 'medium', timeStyle: 'medium', hourCycle: 'h23', timeZone: 'Asia/Seoul',
}).format

const stepNames: Record<string, string> = {
  preflight: '사전 확인',
  prepare_hosts: '서버 준비',
  telegraf: 'Telegraf',
  scap: 'OpenSCAP',
  postgresql: 'PostgreSQL',
  fastapi: 'FastAPI',
  nginx: 'Nginx',
  initial_backup: '초기 백업',
  restore: '백업 복원',
}

const markers = {
  running: { Icon: Clock3, label: '진행 중', tone: 'blue' },
  succeeded: { Icon: Check, label: '완료', tone: 'good' },
  failed: { Icon: X, label: '실패', tone: 'bad' },
  skipped: { Icon: SkipForward, label: '건너뜀', tone: 'muted' },
} satisfies Record<OperationEvent['status'], unknown>

export function useOperationRuns(vpcId?: string): OperationRunState {
  const [state, setState] = useState<{ vpcId: string; value: OperationRunState }>()
  useEffect(() => {
    setState(undefined)
    if (vpcId) return pollOperationRuns(vpcId, (value) => setState({ vpcId, value }))
  }, [vpcId])
  return state && state.vpcId === vpcId ? state.value : emptyOperationRunState
}

function RunMark({ status, run = false }: { status: OperationEvent['status']; run?: boolean }) {
  const { Icon, label, tone } = markers[status]
  return <span className={'badge tag operation-mark ' + tone} role="img" aria-label={run ? 'Ansible 실행 ' + label : label} title={label}>
    <Icon size={15} aria-hidden="true" />
  </span>
}

function OperationTime({ at, full = false }: { at: string; full?: boolean }) {
  const timestamp = Date.parse(at)
  return <time className="mono" dateTime={at} title={formatOperationDateTime(timestamp) + ' KST'}>
    {full ? formatOperationDateTime(timestamp) : formatTime(timestamp)} KST
  </time>
}

export function OperationRunFeed({ state }: { state: OperationRunState }) {
  const status = state.disconnected ? { label: 'Ansible 실행 기록 업데이트 끊김', tone: 'bad' as const, icon: Unplug }
    : state.checkedAt === undefined ? { label: 'Ansible 실행 기록 조회 중', tone: 'blue' as const } : undefined
  return <div className="operation-feed">
    <span className="visually-hidden" role="status">{status?.label}</span>
    {status && <ResourceMark status={status} />}
    {state.checkedAt !== undefined && <span>최근 확인 <OperationTime at={new Date(state.checkedAt).toISOString()} full /></span>}
  </div>
}

export function OperationRunList({ runs, emptyLabel }: { runs: readonly OperationRun[]; emptyLabel?: string }) {
  const current = currentOperationRuns(runs)
  if (!current.length) return emptyLabel ? <p className="subtle">{emptyLabel}</p> : null
  return <div className="operation-runs">
    {current.map((run) => (
      <section key={run.run_id} className="operation-run" aria-label={run.inventory_set + ' 실행 ' + run.run_id}>
        <header>
          <div><strong>{run.inventory_set}</strong><code>실행 ID {run.run_id}</code></div>
          <div className="operation-run-time"><RunMark status={run.status} run /><OperationTime at={run.updated_at} full /></div>
        </header>
        {run.events.length > 0 ? <ol className="operation-steps">
          {latestOperationSteps(run.events).map((event) => <li key={event.step}>
            <RunMark status={event.status} />
            <div><strong>{Object.hasOwn(stepNames, event.step) ? stepNames[event.step] : event.step}</strong>
              {event.node_id && <code>{event.node_id}</code>}
              {event.evidence && <p>{event.evidence}</p>}
            </div>
            <OperationTime at={event.observed_at} />
          </li>)}
        </ol> : <p className="subtle">기록된 단계가 없습니다.</p>}
      </section>
    ))}

  </div>
}

export function ServiceDeployPanel({ state }: { state: OperationRunState }) {
  return <section className="card panel service-deploy-panel" aria-labelledby="service-deploy-title">
    <header className="panel-heading">
      <h2 id="service-deploy-title">서비스 배포</h2>
      <span className="subtle mono">Ansible · {operationRunPollInterval / 1000}초</span>
    </header>
    <div className="operation-run-list">
      <OperationRunFeed state={state} />
      <OperationRunList runs={state.runs.filter(({ kind }) => kind === 'deploy')}
        emptyLabel={state.checkedAt !== undefined ? '기록된 배포 실행이 없습니다.' : undefined} />
    </div>
  </section>
}
