import { Activity, ArrowRight, Database } from 'lucide-react'
import type { AwsInstance } from '../../observations/awsInventory'
import type { DatabaseEvidence } from '../overview/databaseEvidence'
import { OperationRunFeed, OperationRunList } from '../ansible/OperationRunsPanel'
import { recoveryOperationRuns } from '../ansible/operationRuns'
import type { OperationRunState } from '../ansible/operationRuns'
import type { RecoveryStatus, RecoveryWatch } from './recoveryStatus'
import { StatusMark } from '../../components/visuals'
import type { Tone } from '../../components/visuals'
import { formatDateTime, formatTime } from '../../utils/time'
import { incidentHref } from './incidentData'

type Marker = { label: string; tone: Tone }
const watchStates: Record<RecoveryWatch['phase'], Marker> = {
  waiting: { label: '운영 DB 감시 중', tone: 'blue' },
  fenced: { label: '운영 DB 중지 확인', tone: 'blue' },
  completed: { label: '복구 작업 완료', tone: 'good' },
  failed: { label: '복구 작업 확인 필요', tone: 'bad' },
}

function watchMarker(watch: RecoveryWatch | null | undefined): Marker | undefined {
  if (watch === undefined) return
  if (watch === null) return { label: '감시 기록 없음', tone: 'muted' }
  if (watch.phase === 'waiting' && Date.now() - Date.parse(watch.updated_at) > 20_000) {
    return { label: '최근 감시 신호 없음', tone: 'muted' }
  }
  return watchStates[watch.phase]
}

function RecoveryNode({ title, node, id, onSelect }: { title: string; node?: AwsInstance; id?: string; onSelect: (id: string) => void }) {
  return (
    <div className="recovery-node">
      <span>{title}</span>
      {node ? <button type="button" className="edge-node-link" onClick={() => onSelect(node.id)}>{node.name ?? node.id}<small>{node.availability_zone}</small></button> : <strong className="mono">{id ?? '미확인'}</strong>}
    </div>
  )
}

export function RecoveryPanel({ status, watch, error, operations, instances, evidence, onSelect }: {
  status?: RecoveryStatus
  watch?: RecoveryWatch | null
  error?: string
  operations: OperationRunState
  instances: AwsInstance[]
  evidence: DatabaseEvidence
  onSelect: (id: string) => void
}) {
  const scope = status ?? watch
  const primary = instances.find(({ id, role }) => scope ? id === scope.primary_id : role === 'db')
  const target = instances.find(({ id, role }) => role === 'db_restore' && id === scope?.target_id)
    ?? evidence.connections.find(({ database }) => database.role === 'db_restore')?.database
    ?? instances.find(({ role }) => role === 'db_restore')
  if (!target) return null

  const incidentId = status?.target_id === target.id ? status?.incident_id : undefined
  const automatedRuns = incidentId ? recoveryOperationRuns(operations.runs, incidentId, target.id) : []
  const manualRuns = recoveryOperationRuns(operations.runs, null, target.id)
  const phase = status?.phase
  const watcher = watchMarker(watch?.target_id === target.id ? watch : watch === null ? null : undefined)
  const updatedAt = status?.updated_at ?? watch?.updated_at
  const proof = evidence.connections.find(({ database }) => database.id === target.id)
  const restore: Marker = phase === 'restoring' ? { label: '복원 중', tone: 'blue' }
    : phase === 'restore_failed' ? { label: '복원 실패', tone: 'bad' }
    : phase ? { label: '확인서 검증', tone: 'good' } : { label: '대기', tone: 'muted' }
  const dns: Marker = phase === 'dns_active' ? { label: '전환 완료', tone: 'good' }
    : phase === 'dns_observed' ? { label: '레코드 확인', tone: 'blue' }
    : phase === 'switching_dns' ? { label: '전환 중', tone: 'blue' }
    : phase === 'dns_failed' ? { label: '전환 확인 필요', tone: 'bad' } : { label: '대기', tone: 'muted' }
  const app: Marker = proof ? { label: '복구 DB 조회 확인', tone: 'good' }
    : evidence.checks.some(({ state }) => state === 'unavailable') ? { label: 'DB 조회 실패', tone: 'bad' }
    : evidence.checks.some((check) => check.state === 'connected' && check.database.id === target.id) ? { label: '복구 기록 확인 대기', tone: 'muted' }
    : evidence.connections.some(({ database }) => database.id === primary?.id) ? { label: '운영 DB 조회 확인', tone: 'muted' }
    : evidence.checks.some(({ state }) => state === 'unidentified') ? { label: '연결 대상 미확인', tone: 'muted' }
    : { label: '조회 대기', tone: 'muted' }

  return (
    <section className="recovery-panel" aria-labelledby="recovery-title">
      <header><h4 id="recovery-title"><Database size={16} aria-hidden="true" />PostgreSQL 복구</h4>
        <div className="recovery-watch">
          {watcher && <span className={`badge tag ${watcher.tone}`} role="status"><StatusMark tone={watcher.tone} />{watcher.label}</span>}
          {updatedAt && <time className="mono" dateTime={updatedAt} title="최근 DB 복구 기록 (KST)">{formatTime(Date.parse(updatedAt))} KST</time>}
          <a className="btn btn-outline ops-button" href={incidentHref(false, status?.incident_id)}><Activity size={15} aria-hidden="true" />장애 타임라인</a>
        </div>
      </header>
      <div className="recovery-route">
        <RecoveryNode title="운영 DB" node={primary} id={scope?.primary_id} onSelect={onSelect} />
        <ArrowRight size={16} aria-hidden="true" />
        <RecoveryNode title="복구 DB" node={target} onSelect={onSelect} />
      </div>
      <ol className="recovery-stages" aria-label="복구 단계" aria-live="polite">
        {([['백업 복원', restore], ['사설 DNS', dns], ['FastAPI 연결', app]] as const).map(([label, state]) => (
          <li key={label}><span>{label}</span><strong className={`badge tag ${state.tone}`} title={label === '사설 DNS' && status?.change_id ? status.change_id : undefined}><StatusMark tone={state.tone} />{state.label}</strong></li>
        ))}
      </ol>
      {proof && (
        <div className="recovery-query" role="group" aria-label="복구 DB 연결 경로">
          <button type="button" className="edge-node-link" onClick={() => onSelect(proof.app.id)}>{proof.app.name ?? proof.app.id}<small>{proof.app.availability_zone}</small></button>
          <ArrowRight size={14} aria-hidden="true" />
          <button type="button" className="edge-node-link" onClick={() => onSelect(proof.database.id)}>{proof.database.name ?? proof.database.id}<small>{proof.database.availability_zone}</small></button>
          <time className="mono" dateTime={proof.at} title="DB 조회 요청 시각 (KST)">{formatTime(Date.parse(proof.at))} KST</time>
        </div>
      )}
      {(incidentId || manualRuns.length > 0) && <section className="recovery-operations" aria-labelledby="recovery-operations-title">
        <h5 id="recovery-operations-title">Ansible 복구 단계</h5>
        <div className="operation-run-list">
          <OperationRunFeed state={operations} />
          {incidentId && <section className="operation-run-group" aria-label="사고 연동 실행">
            <h6>사고 연동 실행</h6>
            <OperationRunList runs={automatedRuns}
              emptyLabel={operations.checkedAt !== undefined ? '이 사고와 복구 대상에 연결된 Ansible 실행 기록이 없습니다.' : undefined} />
          </section>}
          {manualRuns.length > 0 && <section className="operation-run-group" aria-label="수동 실행">
            <h6>수동 실행</h6>
            <OperationRunList runs={manualRuns} />
          </section>}
        </div>
      </section>}
      {status && <footer>
        <code title={status.endpoint}>{status.endpoint}</code>
        <span className="mono" title={status.backup_id}>백업 {status.backup_id.slice(0, 8)}</span>
        {status.backup_created_at && Number.isFinite(Date.parse(status.backup_created_at)) && (
          <time dateTime={status.backup_created_at} title="백업 생성 시각 (KST)">{formatDateTime(Date.parse(status.backup_created_at))} KST</time>
        )}
      </footer>}
      {error && <p className="live-empty" role="status">{error}</p>}
    </section>
  )
}
