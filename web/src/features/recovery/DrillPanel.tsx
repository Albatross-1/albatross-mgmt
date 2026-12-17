import { useRef, useState } from 'react'
import { jsonPost } from '../../api/client'
import { DownloadButtons } from '../reports/ReportDownloadButtons'
import { downloadFile, downloadHtml } from '../reports/reportDownload'
import { recoveryHtml, recoveryWorkbook } from './recoveryExports'
import { atKst } from './recoveryReport'
import { recoveryPath, recoveryRequest, recoveryRunMessage, type RecoveryPolicy } from './manualRecovery'
import { activeDrill, drillState, kinds, loadReport, sampleHealth, type Drill, type Kind } from './drills'

function Chart({ item }: { item: Drill }) {
  const samples = item.samples
  const last = samples.at(-1)
  if (!last || item.kind === 'fault') return null
  const start = Date.parse(samples[0].at)
  const span = Math.max(Date.parse(last.at) - start, 1000)
  const points = (key: 'cpu' | 'memory') => samples.map(s =>
    (Date.parse(s.at) - start) / span * 300 + ',' + (100 - s[key])).join(' ')
  return <div className="drill-chart">
    <div><strong>CPU {last.cpu}%</strong><strong>메모리 {last.memory}%</strong></div>
    <svg viewBox="-3 -3 306 106" role="img" aria-label="시간별 CPU와 메모리 사용률, 0에서 100퍼센트">
      {[0, 25, 50, 75, 100].map(y => <path key={y} d={`M0 ${y}h300`} stroke="#dce4ee"/>)}
      {(['cpu', 'memory'] as const).map(key => <polyline key={key} fill="none" strokeWidth="2.5"
        stroke={key === 'cpu' ? '#1755bd' : '#b04512'} points={points(key)}/>)}
    </svg>
    <div><span>서비스 {sampleHealth(last.service)}</span><span>{item.role.startsWith('db') ? 'Writer' : 'ALB'} {sampleHealth(last.alb)}</span></div>
    <small>마지막 표본 {atKst(last.at)} KST</small>
  </div>
}

const reasons: Record<string, string> = {
  insufficient_headroom: '목표가 현재 사용률보다 낮거나 자원 여유가 부족합니다.',
  not_normalized: '자원 또는 서비스의 정상 복귀를 확인하지 못했습니다.',
  db_not_ready: 'DB 두 대의 역할과 복제 상태를 확인하세요.',
  drill_not_ready: '같은 ALB 대상 그룹의 정상 서버를 확인하세요.',
  safety: '서비스, 연결 상태 또는 자원 사용량을 확인하고 점검을 중단했습니다.',
  cancelled: '운영자가 중지했습니다.', finished: '부하 종료 후 정상화 확인',
}
function message(d: Drill) {
  return reasons[d.code] ?? recoveryRunMessage({ code: d.code, status: 'verification_required' })
}

export function DrillPanel({ stack, vpc, instance, role, name, policy, disabled, items, count, refresh, error, renderDemo }: {
  renderDemo?: (serviceButton: React.ReactNode, busy: boolean) => React.ReactNode
  stack: string; vpc: string; instance: string; name: string; role: 'web' | 'api' | 'db' | 'db_standby'; policy?: RecoveryPolicy
  disabled: boolean; items: Drill[]; count: number; refresh: () => void; error?: string
}) {
  const [kind, setKind] = useState<Kind>('cpu')
  const [cpu, setCpu] = useState(40)
  const [memory, setMemory] = useState(50)
  const [seconds, setSeconds] = useState(60)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState('')
  const request = useRef<{ key: string; body: string }>(null)
  const current = items.find(activeDrill) ?? items[0]
  const running = current && activeDrill(current)
  const ready = policy && (policy.revision > 0 || role.startsWith('db')) && !disabled && !running && !busy && !error && current?.status !== 'waiting'
  const path = recoveryPath(stack) + '/drills'
  async function send(task: Kind | 'stop') {
    if (busy || (task !== 'stop' && (!policy || !ready))) return
    const auto = policy?.auto_restart && !policy.maintenance
    const database = role === 'db' || role === 'db_standby'
    const prompt = task === 'fault'
      ? (database ? 'PostgreSQL(Patroni)' : role === 'web' ? 'Nginx' : 'FastAPI') + ' 서비스를 실제로 중지합니다. ' + (auto ? '장애 감지 후 자동 복구를 시도합니다.' : '직접 재시작할 때까지 중지될 수 있습니다.')
      : '실제 서버에 ' + seconds + '초 동안 부하를 줍니다. 응답이 느려질 수 있습니다.'
    if (task !== 'stop' && !window.confirm(name + ' (' + instance + ')\n' + (database ? 'DB 연결이나 트랜잭션이 끊기고 리더가 변경될 수 있습니다. 백업을 확인하세요.\n' : '') + prompt + '\n실행하시겠습니까?')) return
    setFailure('')
    setBusy(true)
    try {
      if (task === 'stop') {
        await recoveryRequest(path + '/' + current.run_id + '/stop', { method: 'POST' })
      } else {
        const body = { instance_id: instance, role, vpc, revision: policy!.revision, kind: task,
          cpu: task === 'cpu' || task === 'combined' ? cpu : 0,
          memory: task === 'memory' || task === 'combined' ? memory : 0, seconds: task === 'fault' ? 0 : seconds }
        const payload = JSON.stringify(body)
        if (request.current?.body !== payload) request.current = { key: crypto.randomUUID(), body: payload }
        await recoveryRequest(path, jsonPost(body, request.current.key))
        request.current = null
      }
    } catch (e) {
      setFailure(e instanceof Error ? e.message : '요청 결과를 확인하세요.')
    } finally {
      refresh()
      setBusy(false)
    }
  }

  const serviceButton = <button type="button" className="btn btn-outline ops-button" disabled={!ready}
    onClick={() => void send('fault')}>서비스 복구 시연</button>
  return <div className="drill-control">
    {renderDemo?.(serviceButton, busy || !!running || current?.status === 'waiting') ?? serviceButton}
    {policy?.maintenance && <strong>부하 점검 {count}회</strong>}
    {policy?.maintenance && !running && <form onSubmit={e => { e.preventDefault(); void send(kind) }}>
      <label>종류<select value={kind} onChange={e => setKind(e.target.value as Kind)}>
        <option value="cpu">CPU</option><option value="memory">메모리</option><option value="combined">복합</option>
      </select></label>
      {kind !== 'memory' && <label>CPU (%)<input type="number" required min={10} max={70} value={cpu}
        onChange={e => setCpu(Number(e.target.value))}/></label>}
      {kind !== 'cpu' && <label>메모리 (%)<input type="number" required min={10} max={65} value={memory}
        onChange={e => setMemory(Number(e.target.value))}/></label>}
      <label>시간 (초)<input type="number" required min={30} max={180} value={seconds}
        onChange={e => setSeconds(Number(e.target.value))}/></label>
      <small>목표 상한 CPU 70% · 메모리 65% · 30~180초. 종료 후 상태를 확인하고 점검을 종료하세요.</small>
      <button disabled={!ready} type="submit">부하 점검 실행</button>
    </form>}
    {current && <>
      <span role="status">{kinds[current.kind]} · {drillState(current)} · {atKst(current.updated_at)}</span>
      {running && current.kind !== 'fault' && <button className="drill-stop" type="button"
        disabled={busy || Boolean(current.stop)} onClick={() => void send('stop')}>긴급 중지</button>}
      {['failed','verification_required','safety'].includes(current.status) && <span>{message(current)}</span>}
      {current.status === 'waiting' && current.recovery_id && <span>연결된 복구 작업의 진행 상태를 확인하세요.</span>}
      {current.status === 'waiting' && !current.recovery_id && <span>{policy?.auto_restart && !policy.maintenance
        ? '자동 복구 조건 확인 중' : '위의 서비스 복구 버튼으로 복구하세요.'}</span>}
      <Chart item={current}/>
    </>}
    {(failure || error) && <span role="alert">{failure || error}</span>}
  </div>
}

export function MaintenanceHistory({ items, stack, count }: { items: Drill[]; stack: string; count: number }) {
  const loads = items.filter(d => d.kind !== 'fault')
  if (!loads.length) return null
  return <section className="drill-history"><h2>점검 타임라인 · 실행 {count}회</h2>
    {loads.map(item => {
      const report = loadReport(item, stack)
      const file = 'maintenance-' + item.run_id
      return <details key={item.run_id}>
        <summary>{atKst(item.created_at)} · {item.name} · {kinds[item.kind]} · {drillState(item)}</summary>
        <div className="drill-body">
          <Chart item={item}/>
          <div><p>목표 CPU {item.settings.cpu || '—'}% · 메모리 {item.settings.memory || '—'}% · {item.settings.seconds}초</p>
            <p>자원 정상화 {report.elapsed} · {activeDrill(item) ? '점검 중' : message(item)}</p>
            {item.incident_at && <p>이상 관측 {atKst(item.incident_at)} · 복구 작업 {item.recovery_id ?? '미접수'}</p>}
            {!activeDrill(item) && <DownloadButtons onHtml={() => downloadHtml(file + '.html', recoveryHtml(report))}
              onXlsx={async () => downloadFile(file + '.xlsx', await recoveryWorkbook(report))}/>}
          </div>
        </div>
        <div className="incident-table-wrap"><table className="incident-table">
          <thead><tr>{report.headers.map(h => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>{report.rows.map((row,i) => <tr key={i}>{row.map((cell,j) => <td key={j}>{cell}</td>)}</tr>)}</tbody>
        </table></div>
      </details>
    })}
  </section>
}
