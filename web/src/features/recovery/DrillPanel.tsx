import { useRef, useState } from 'react' /* 복구 훈련에 필요한 React 기능을 불러온다 */
import { jsonPost } from '../../api/client' /* 복구 훈련에 필요한 client 모듈을 불러온다 */
import { DownloadButtons } from '../reports/ReportDownloadButtons' /* 복구 훈련에 필요한 ReportDownloadButtons 모듈을 불러온다 */
import { downloadFile, downloadHtml } from '../reports/reportDownload' /* 복구 훈련에 필요한 reportDownload 모듈을 불러온다 */
import { recoveryHtml, recoveryWorkbook } from './recoveryExports' /* 복구 훈련에 필요한 recoveryExports 모듈을 불러온다 */
import { atKst } from './recoveryReport' /* 복구 훈련에 필요한 recoveryReport 모듈을 불러온다 */
import { recoveryPath, recoveryRequest, recoveryRunMessage, type RecoveryPolicy } from './manualRecovery' /* 복구 훈련에 필요한 manualRecovery 모듈을 불러온다 */
import { activeDrill, drillState, kinds, loadReport, sampleHealth, type Drill, type Kind } from './drills' /* 복구 훈련에 필요한 drills 모듈을 불러온다 */

function Chart({ item }: { item: Drill }) { /* 복구 훈련의 Chart을 화면에 구성한다 */
  const samples = item.samples /* 복구 훈련의 측정값 목록을 정한다 */
  const last = samples.at(-1) /* at 호출 결과를 마지막 값으로 사용한다 */
  if (!last || item.kind === 'fault') return null /* 마지막 조건에 해당하면 여기서 결과를 반환한다 */
  const start = Date.parse(samples[0].at) /* parse 호출 결과를 시작 값으로 사용한다 */
  const span = Math.max(Date.parse(last.at) - start, 1000) /* max 호출 결과를 span 값으로 사용한다 */
  const points = (key: 'cpu' | 'memory') => samples.map(s => /* 각 항목을 변환해 측정값 목록을 만든다 */
    (Date.parse(s.at) - start) / span * 300 + ',' + (100 - s[key])).join(' ') /* 날짜를 points 처리에 사용한다 */
  return <div className="drill-chart">{/* 복구 훈련 영역을 배치한다 */}
    <div><strong>CPU {last.cpu}%</strong><strong>메모리 {last.memory}%</strong></div>{/* 복구 훈련 영역을 배치한다 */}
    <svg viewBox="-3 -3 306 106" role="img" aria-label="시간별 CPU와 메모리 사용률, 0에서 100퍼센트">{/* 복구 훈련 벡터 그림을 배치한다 */}
      {[0, 25, 50, 75, 100].map(y => <path key={y} d={`M0 ${y}h300`} stroke="#dce4ee"/>)}{/* 복구 훈련에서 사용할 콜백의 입력과 동작을 지정한다 */}
      {(['cpu', 'memory'] as const).map(key => <polyline key={key} fill="none" strokeWidth="2.5" /* 복구 훈련에서 사용할 콜백의 입력과 동작을 지정한다 */
        stroke={key === 'cpu' ? '#1755bd' : '#b04512'} points={points(key)}/>)}{/* stroke를 하위 컴포넌트에 전달한다 */}
    </svg>{/* 복구 훈련 벡터 그림을 닫는다 */}
    <div><span>서비스 {sampleHealth(last.service)}</span><span>{item.role.startsWith('db') ? 'Writer' : 'ALB'} {sampleHealth(last.alb)}</span></div>{/* 복구 훈련 영역을 배치한다 */}
    <small>마지막 표본 {atKst(last.at)} KST</small>{/* 복구 훈련 보조 설명을 배치한다 */}
  </div> /* 복구 훈련 영역을 닫는다 */
} /* Chart의 처리 범위를 닫는다 */

const reasons: Record<string, string> = { /* 복구 훈련의 reasons을 정한다 */
  insufficient_headroom: '목표가 현재 사용률보다 낮거나 자원 여유가 부족합니다.', /* insufficient_headroom 값에 표시할 문구를 연결한다 */
  not_normalized: '자원 또는 서비스의 정상 복귀를 확인하지 못했습니다.', /* not_normalized 값에 표시할 문구를 연결한다 */
  db_not_ready: 'DB 두 대의 역할과 복제 상태를 확인하세요.', /* DB 미확인 준비 여부 항목에 대응하는 값을 지정한다 */
  drill_not_ready: '같은 ALB 대상 그룹의 정상 서버를 확인하세요.', /* 훈련 미확인 준비 여부 값에 표시할 문구를 연결한다 */
  safety: '서비스, 연결 상태 또는 자원 사용량을 확인하고 점검을 중단했습니다.', /* safety 값에 표시할 문구를 연결한다 */
  cancelled: '운영자가 중지했습니다.', finished: '부하 종료 후 정상화 확인', /* cancelled 값에 표시할 문구를 연결한다 */
} /* 복구 훈련의 처리 범위를 닫는다 */
function message(d: Drill) { /* d를 받아 복구 훈련의 message 작업을 처리한다 */
  return reasons[d.code] ?? recoveryRunMessage({ code: d.code, status: 'verification_required' }) /* 복구 훈련 처리 결과를 호출부에 반환한다 */
} /* message의 처리 범위를 닫는다 */

export function DrillPanel({ stack, vpc, instance, role, name, policy, disabled, items, count, refresh, error, renderDemo }: { /* 복구 훈련의 DrillPanel을 화면에 구성한다 */
  renderDemo?: (serviceButton: React.ReactNode, busy: boolean) => React.ReactNode /* renderDemo 호출에 필요한 인수를 정한다 */
  stack: string; vpc: string; instance: string; name: string; role: 'web' | 'api' | 'db' | 'db_standby'; policy?: RecoveryPolicy /* 스택 항목에 대응하는 값을 지정한다 */
  disabled: boolean; items: Drill[]; count: number; refresh: () => void; error?: string /* 비활성 상태 항목에 대응하는 값을 지정한다 */
}) { /* DrillPanel의 처리 단계를 마친다 */
  const [kind, setKind] = useState<Kind>('cpu') /* 유형을 화면 상태로 두고 갱신 함수를 받는다 */
  const [cpu, setCpu] = useState(40) /* CPU를 화면 상태로 두고 갱신 함수를 받는다 */
  const [memory, setMemory] = useState(50) /* 메모리를 화면 상태로 두고 갱신 함수를 받는다 */
  const [seconds, setSeconds] = useState(60) /* 초를 화면 상태로 두고 갱신 함수를 받는다 */
  const [busy, setBusy] = useState(false) /* 작업 진행 여부를 화면 상태로 두고 갱신 함수를 받는다 */
  const [failure, setFailure] = useState('') /* 실패를 화면 상태로 두고 갱신 함수를 받는다 */
  const request = useRef<{ key: string; body: string }>(null) /* 렌더링 사이에 요청을 보관할 참조를 만든다 */
  const current = items.find(activeDrill) ?? items[0] /* 현재 조건을 만족하는 항목을 찾는다 */
  const running = current && activeDrill(current) /* 실행 중인 값을 결정할 조건을 비교한다 */
  const ready = policy && (policy.revision > 0 || role.startsWith('db')) && !disabled && !running && !busy && !error && current?.status !== 'waiting' /* 준비 여부 값을 결정할 조건을 비교한다 */
  const path = recoveryPath(stack) + '/drills' /* recoveryPath 호출 결과를 경로 값으로 사용한다 */
  async function send(task: Kind | 'stop') { /* 작업을 받아 복구 훈련의 send 작업을 처리한다 */
    if (busy || (task !== 'stop' && (!policy || !ready))) return /* 작업 진행 여부 값이 비교 기준과 일치하는지 확인한다 */
    const auto = policy?.auto_restart && !policy.maintenance /* 자동 값을 결정할 조건을 비교한다 */
    const database = role === 'db' || role === 'db_standby' /* 데이터베이스 값을 결정할 조건을 비교한다 */
    const prompt = task === 'fault' /* prompt 값을 결정할 조건을 비교한다 */
      ? (database ? 'PostgreSQL(Patroni)' : role === 'web' ? 'Nginx' : 'FastAPI') + ' 서비스를 실제로 중지합니다. ' + (auto ? '장애 감지 후 자동 복구를 시도합니다.' : '직접 재시작할 때까지 중지될 수 있습니다.') /* 복구 훈련 조건이 참일 때 사용할 값을 정한다 */
      : '실제 서버에 ' + seconds + '초 동안 부하를 줍니다. 응답이 느려질 수 있습니다.' /* 복구 훈련 조건이 거짓일 때 사용할 값을 정한다 */
    if (task !== 'stop' && !window.confirm(name + ' (' + instance + ')\n' + (database ? 'DB 연결이나 트랜잭션이 끊기고 리더가 변경될 수 있습니다. 백업을 확인하세요.\n' : '') + prompt + '\n실행하시겠습니까?')) return /* 작업 값이 비교 기준과 일치하는지 확인한다 */
    setFailure('') /* 실패를 새 상태로 갱신한다 */
    setBusy(true) /* 작업 진행 여부를 새 상태로 갱신한다 */
    try { /* 복구 훈련 작업 중 발생할 예외를 이 범위에서 처리한다 */
      if (task === 'stop') { /* 작업 값이 비교 기준과 일치하는지 확인한다 */
        await recoveryRequest(path + '/' + current.run_id + '/stop', { method: 'POST' }) /* 복구 훈련에서 recoveryRequest을 호출한다 */
      } else { /* 복구 훈련에서 앞 조건에 해당하지 않는 경우를 처리한다 */
        const body = { instance_id: instance, role, vpc, revision: policy!.revision, kind: task, /* 복구 훈련의 본문을 정한다 */
          cpu: task === 'cpu' || task === 'combined' ? cpu : 0, /* CPU 항목에 대응하는 값을 지정한다 */
          memory: task === 'memory' || task === 'combined' ? memory : 0, seconds: task === 'fault' ? 0 : seconds } /* 메모리 항목에 대응하는 값을 지정한다 */
        const payload = JSON.stringify(body) /* stringify 호출 결과를 전송 데이터 값으로 사용한다 */
        if (request.current?.body !== payload) request.current = { key: crypto.randomUUID(), body: payload } /* request.current 값이 비교 기준과 일치하는지 확인한다 */
        await recoveryRequest(path, jsonPost(body, request.current.key)) /* 복구 훈련에서 recoveryRequest을 호출한다 */
        request.current = null /* request.current 값이 아직 없음을 나타낸다 */
      } /* send의 처리 범위를 닫는다 */
    } catch (e) { /* 복구 훈련에서 처리 중 발생한 오류를 받아 처리한다 */
      setFailure(e instanceof Error ? e.message : '요청 결과를 확인하세요.') /* 실패를 새 상태로 갱신한다 */
    } finally { /* 복구 훈련 성공 여부와 관계없이 마무리한다 */
      refresh() /* 복구 훈련에서 refresh을 호출한다 */
      setBusy(false) /* 작업 진행 여부를 새 상태로 갱신한다 */
    } /* send의 처리 범위를 닫는다 */
  } /* send의 처리 범위를 닫는다 */

  const serviceButton = <button type="button" className="btn btn-outline ops-button" disabled={!ready} /* 복구 훈련의 서비스 버튼을 정한다 */
    onClick={() => void send('fault')}>서비스 복구 시연</button> /* 복구 훈련에서 클릭할 때 처리할 작업을 연결한다 */
  return <div className="drill-control">{/* 복구 훈련 영역을 배치한다 */}
    {renderDemo?.(serviceButton, busy || !!running || current?.status === 'waiting') ?? serviceButton}{/* 표시 조건에 맞는 복구 훈련 내용만 렌더링한다 */}
    {policy?.maintenance && <strong>부하 점검 {count}회</strong>}{/* 표시 조건에 맞는 복구 훈련 내용만 렌더링한다 */}
    {policy?.maintenance && !running && <form onSubmit={e => { e.preventDefault(); void send(kind) }}>{/* 표시 조건에 맞는 복구 훈련 내용만 렌더링한다 */}
      <label>종류<select value={kind} onChange={e => setKind(e.target.value as Kind)}>{/* ‘종류’ 입력 안내를 표시한다 */}
        <option value="cpu">CPU</option><option value="memory">메모리</option><option value="combined">복합</option>{/* ‘메모리’ 선택지를 표시한다 */}
      </select></label>{/* 복구 훈련 선택 목록을 닫는다 */}
      {kind !== 'memory' && <label>CPU (%)<input type="number" required min={10} max={70} value={cpu} /* 표시 조건에 맞는 복구 훈련 내용만 렌더링한다 */
        onChange={e => setCpu(Number(e.target.value))}/></label>}{/* 복구 훈련에서 입력값이 바뀔 때 상태를 갱신한다 */}
      {kind !== 'cpu' && <label>메모리 (%)<input type="number" required min={10} max={65} value={memory} /* 표시 조건에 맞는 복구 훈련 내용만 렌더링한다 */
        onChange={e => setMemory(Number(e.target.value))}/></label>}{/* 복구 훈련에서 입력값이 바뀔 때 상태를 갱신한다 */}
      <label>시간 (초)<input type="number" required min={30} max={180} value={seconds} /* ‘시간 (초)’ 입력 안내를 표시한다 */
        onChange={e => setSeconds(Number(e.target.value))}/></label>{/* 복구 훈련에서 입력값이 바뀔 때 상태를 갱신한다 */}
      <small>목표 상한 CPU 70% · 메모리 65% · 30~180초. 종료 후 상태를 확인하고 점검을 종료하세요.</small>{/* 복구 훈련 보조 설명을 배치한다 */}
      <button disabled={!ready} type="submit">부하 점검 실행</button>{/* ‘부하 점검 실행’ 버튼을 표시한다 */}
    </form>}{/* 복구 훈련 입력 양식을 닫는다 */}
    {current && <>{/* 표시 조건에 맞는 복구 훈련 내용만 렌더링한다 */}
      <span role="status">{kinds[current.kind]} · {drillState(current)} · {atKst(current.updated_at)}</span>{/* 복구 훈련 문구를 배치한다 */}
      {running && current.kind !== 'fault' && <button className="drill-stop" type="button" /* 표시 조건에 맞는 복구 훈련 내용만 렌더링한다 */
        disabled={busy || Boolean(current.stop)} onClick={() => void send('stop')}>긴급 중지</button>}{/* 복구 훈련에서 조작을 막을 조건을 지정한다 */}
      {['failed','verification_required','safety'].includes(current.status) && <span>{message(current)}</span>}{/* 표시 조건에 맞는 복구 훈련 내용만 렌더링한다 */}
      {current.status === 'waiting' && current.recovery_id && <span>연결된 복구 작업의 진행 상태를 확인하세요.</span>}{/* 표시 조건에 맞는 복구 훈련 내용만 렌더링한다 */}
      {current.status === 'waiting' && !current.recovery_id && <span>{policy?.auto_restart && !policy.maintenance /* 표시 조건에 맞는 복구 훈련 내용만 렌더링한다 */
        ? '자동 복구 조건 확인 중' : '위의 서비스 복구 버튼으로 복구하세요.'}</span>}{/* 복구 훈련 조건이 참일 때 사용할 값을 정한다 */}
      <Chart item={current}/>{/* 복구 훈련에서 Chart을 렌더링한다 */}
    </>}{/* 복구 훈련에서 여러 요소를 추가 태그 없이 묶는다 */}
    {(failure || error) && <span role="alert">{failure || error}</span>}{/* 표시 조건에 맞는 복구 훈련 내용만 렌더링한다 */}
  </div> /* 복구 훈련 영역을 닫는다 */
} /* DrillPanel의 처리 범위를 닫는다 */

export function MaintenanceHistory({ items, stack, count }: { items: Drill[]; stack: string; count: number }) { /* 복구 훈련의 MaintenanceHistory를 화면에 구성한다 */
  const loads = items.filter(d => d.kind !== 'fault') /* loads 조건에 맞는 항목만 남긴다 */
  if (!loads.length) return null /* loads.length 조건에 해당하면 여기서 결과를 반환한다 */
  return <section className="drill-history"><h2>점검 타임라인 · 실행 {count}회</h2>{/* 복구 훈련 구역을 배치한다 */}
    {loads.map(item => { /* loads을 순서대로 화면에 표시한다 */
      const report = loadReport(item, stack) /* loadReport 호출 결과를 보고서 값으로 사용한다 */
      const file = 'maintenance-' + item.run_id /* 복구 훈련의 파일을 정한다 */
      return <details key={item.run_id}>{/* 복구 훈련 상세 영역을 배치한다 */}
        <summary>{atKst(item.created_at)} · {item.name} · {kinds[item.kind]} · {drillState(item)}</summary>{/* 복구 훈련 펼침 제목을 배치한다 */}
        <div className="drill-body">{/* 복구 훈련 영역을 배치한다 */}
          <Chart item={item}/>{/* 복구 훈련에서 Chart을 렌더링한다 */}
          <div><p>목표 CPU {item.settings.cpu || '—'}% · 메모리 {item.settings.memory || '—'}% · {item.settings.seconds}초</p>{/* 복구 훈련 영역을 배치한다 */}
            <p>자원 정상화 {report.elapsed} · {activeDrill(item) ? '점검 중' : message(item)}</p>{/* 복구 훈련 문단을 배치한다 */}
            {item.incident_at && <p>이상 관측 {atKst(item.incident_at)} · 복구 작업 {item.recovery_id ?? '미접수'}</p>}{/* 표시 조건에 맞는 복구 훈련 내용만 렌더링한다 */}
            {!activeDrill(item) && <DownloadButtons onHtml={() => downloadHtml(file + '.html', recoveryHtml(report))} /* 표시 조건에 맞는 복구 훈련 내용만 렌더링한다 */
              onXlsx={async () => downloadFile(file + '.xlsx', await recoveryWorkbook(report))}/>}{/* onXlsx을 하위 컴포넌트에 전달한다 */}
          </div>{/* 복구 훈련 영역을 닫는다 */}
        </div>{/* 복구 훈련 영역을 닫는다 */}
        <div className="incident-table-wrap"><table className="incident-table">{/* 복구 훈련 영역을 배치한다 */}
          <thead><tr>{report.headers.map(h => <th key={h}>{h}</th>)}</tr></thead>{/* 복구 훈련 표 머리글을 배치한다 */}
          <tbody>{report.rows.map((row,i) => <tr key={i}>{row.map((cell,j) => <td key={j}>{cell}</td>)}</tr>)}</tbody>{/* 복구 훈련 표 본문을 배치한다 */}
        </table></div>{/* 복구 훈련 표를 닫는다 */}
      </details> /* 복구 훈련 상세 영역을 닫는다 */
    })}{/* MaintenanceHistory의 처리 범위를 닫는다 */}
  </section> /* 복구 훈련 구역을 닫는다 */
} /* MaintenanceHistory의 처리 범위를 닫는다 */
