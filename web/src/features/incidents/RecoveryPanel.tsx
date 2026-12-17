import { Activity, ArrowRight, Database } from 'lucide-react' /* DB 복구에 쓸 아이콘을 선택한다 */
import type { AwsInstance } from '../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import type { DatabaseEvidence } from '../overview/databaseEvidence' /* databaseEvidence에서 타입 정보만 가져온다 */
import { OperationRunFeed, OperationRunList } from '../ansible/OperationRunsPanel' /* DB 복구에 필요한 OperationRunsPanel 모듈을 불러온다 */
import { recoveryOperationRuns } from '../ansible/operationRuns' /* DB 복구에 필요한 operationRuns 모듈을 불러온다 */
import type { OperationRunState } from '../ansible/operationRuns' /* operationRuns에서 타입 정보만 가져온다 */
import type { RecoveryStatus, RecoveryWatch } from './recoveryStatus' /* recoveryStatus에서 타입 정보만 가져온다 */
import { StatusMark } from '../../components/visuals' /* DB 복구에 필요한 visuals 모듈을 불러온다 */
import type { Tone } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */
import { formatDateTime, formatTime } from '../../utils/time' /* DB 복구에 필요한 time 모듈을 불러온다 */
import { incidentHref } from './incidentData' /* DB 복구에 필요한 incidentData 모듈을 불러온다 */

type Marker = { label: string; tone: Tone } /* DB 복구에서 사용할 Marker 타입을 정의한다 */
const watchStates: Record<RecoveryWatch['phase'], Marker> = { /* DB 복구의 watchStates을 정한다 */
  waiting: { label: '운영 DB 감시 중', tone: 'blue' }, /* waiting 값에 표시할 문구를 연결한다 */
  fenced: { label: '운영 DB 중지 확인', tone: 'blue' }, /* fenced 값에 표시할 문구를 연결한다 */
  completed: { label: '복구 작업 완료', tone: 'good' }, /* 완료 값에 표시할 문구를 연결한다 */
  failed: { label: '복구 작업 확인 필요', tone: 'bad' }, /* 실패 값에 표시할 문구를 연결한다 */
} /* DB 복구의 처리 범위를 닫는다 */

function watchMarker(watch: RecoveryWatch | null | undefined): Marker | undefined { /* DB 복구에서 marker을 감시한다 */
  if (watch === undefined) return /* watch 값이 있는지 확인한다 */
  if (watch === null) return { label: '감시 기록 없음', tone: 'muted' } /* watch 값이 있는지 확인한다 */
  if (watch.phase === 'waiting' && Date.now() - Date.parse(watch.updated_at) > 20_000) { /* watch.phase 값이 비교 기준과 일치하는지 확인한다 */
    return { label: '최근 감시 신호 없음', tone: 'muted' } /* DB 복구 처리 결과를 호출부에 반환한다 */
  } /* watchMarker의 처리 범위를 닫는다 */
  return watchStates[watch.phase] /* DB 복구 처리 결과를 호출부에 반환한다 */
} /* watchMarker의 처리 범위를 닫는다 */

function RecoveryNode({ title, node, id, onSelect }: { title: string; node?: AwsInstance; id?: string; onSelect: (id: string) => void }) { /* DB 복구의 RecoveryNode를 화면에 구성한다 */
  return ( /* DB 복구 처리 결과를 호출부에 반환한다 */
    <div className="recovery-node">{/* DB 복구 영역을 배치한다 */}
      <span>{title}</span>{/* 제목을 문구에 표시한다 */}
      {node ? <button type="button" className="edge-node-link" onClick={() => onSelect(node.id)}>{node.name ?? node.id}<small>{node.availability_zone}</small></button> : <strong className="mono">{id ?? '미확인'}</strong>}{/* 표시 조건에 맞는 DB 복구 내용만 렌더링한다 */}
    </div> /* DB 복구 영역을 닫는다 */
  ) /* RecoveryNode의 인수 구성을 마친다 */
} /* RecoveryNode의 처리 범위를 닫는다 */

export function RecoveryPanel({ status, watch, error, operations, instances, evidence, onSelect }: { /* DB 복구의 RecoveryPanel을 화면에 구성한다 */
  status?: RecoveryStatus /* 상태 항목에 대응하는 값을 지정한다 */
  watch?: RecoveryWatch | null /* watch 항목에 대응하는 값을 지정한다 */
  error?: string /* 오류 항목에 대응하는 값을 지정한다 */
  operations: OperationRunState /* operations 항목에 대응하는 값을 지정한다 */
  instances: AwsInstance[] /* 인스턴스 목록 항목에 대응하는 값을 지정한다 */
  evidence: DatabaseEvidence /* 판정 근거 항목에 대응하는 값을 지정한다 */
  onSelect: (id: string) => void /* onSelect 호출에 필요한 인수를 정한다 */
}) { /* RecoveryPanel의 처리 단계를 마친다 */
  const scope = status ?? watch /* DB 복구의 범위를 정한다 */
  const primary = instances.find(({ id, role }) => scope ? id === scope.primary_id : role === 'db') /* Primary 조건을 만족하는 항목을 찾는다 */
  const target = instances.find(({ id, role }) => role === 'db_restore' && id === scope?.target_id) /* 대상 조건을 만족하는 항목을 찾는다 */
    ?? evidence.connections.find(({ database }) => database.role === 'db_restore')?.database /* DB 복구 조건이 참일 때 사용할 값을 정한다 */
    ?? instances.find(({ role }) => role === 'db_restore') /* DB 복구 조건이 참일 때 사용할 값을 정한다 */
  if (!target) return null /* 대상 조건에 해당하면 여기서 결과를 반환한다 */

  const incidentId = status?.target_id === target.id ? status?.incident_id : undefined /* 사고 ID 값을 결정할 조건을 비교한다 */
  const automatedRuns = incidentId ? recoveryOperationRuns(operations.runs, incidentId, target.id) : [] /* 조건에 맞춰 automatedRuns을 선택한다 */
  const manualRuns = recoveryOperationRuns(operations.runs, null, target.id) /* recoveryOperationRuns 호출 결과를 수동 실행 목록 값으로 사용한다 */
  const phase = status?.phase /* DB 복구의 단계를 정한다 */
  const watcher = watchMarker(watch?.target_id === target.id ? watch : watch === null ? null : undefined) /* watcher 값을 결정할 조건을 비교한다 */
  const updatedAt = status?.updated_at ?? watch?.updated_at /* DB 복구의 수정 시각을 정한다 */
  const proof = evidence.connections.find(({ database }) => database.id === target.id) /* proof 조건을 만족하는 항목을 찾는다 */
  const restore: Marker = phase === 'restoring' ? { label: '복원 중', tone: 'blue' } /* 복원 값을 결정할 조건을 비교한다 */
    : phase === 'restore_failed' ? { label: '복원 실패', tone: 'bad' } /* DB 복구 조건이 거짓일 때 사용할 값을 정한다 */
    : phase ? { label: '확인서 검증', tone: 'good' } : { label: '대기', tone: 'muted' } /* DB 복구 조건이 거짓일 때 사용할 값을 정한다 */
  const dns: Marker = phase === 'dns_active' ? { label: '전환 완료', tone: 'good' } /* DNS 값을 결정할 조건을 비교한다 */
    : phase === 'dns_observed' ? { label: '레코드 확인', tone: 'blue' } /* DB 복구 조건이 거짓일 때 사용할 값을 정한다 */
    : phase === 'switching_dns' ? { label: '전환 중', tone: 'blue' } /* DB 복구 조건이 거짓일 때 사용할 값을 정한다 */
    : phase === 'dns_failed' ? { label: '전환 확인 필요', tone: 'bad' } : { label: '대기', tone: 'muted' } /* DB 복구 조건이 거짓일 때 사용할 값을 정한다 */
  const app: Marker = proof ? { label: '복구 DB 조회 확인', tone: 'good' } /* 조건에 맞춰 애플리케이션을 선택한다 */
    : evidence.checks.some(({ state }) => state === 'unavailable') ? { label: 'DB 조회 실패', tone: 'bad' } /* DB 복구 조건이 거짓일 때 사용할 값을 정한다 */
    : evidence.checks.some((check) => check.state === 'connected' && check.database.id === target.id) ? { label: '복구 기록 확인 대기', tone: 'muted' } /* DB 복구 조건이 거짓일 때 사용할 값을 정한다 */
    : evidence.connections.some(({ database }) => database.id === primary?.id) ? { label: '운영 DB 조회 확인', tone: 'muted' } /* DB 복구 조건이 거짓일 때 사용할 값을 정한다 */
    : evidence.checks.some(({ state }) => state === 'unidentified') ? { label: '연결 대상 미확인', tone: 'muted' } /* DB 복구 조건이 거짓일 때 사용할 값을 정한다 */
    : { label: '조회 대기', tone: 'muted' } /* DB 복구 조건이 거짓일 때 사용할 값을 정한다 */

  return ( /* DB 복구 처리 결과를 호출부에 반환한다 */
    <section className="recovery-panel" aria-labelledby="recovery-title">{/* DB 복구 구역을 배치한다 */}
      <header><h4 id="recovery-title"><Database size={16} aria-hidden="true" />PostgreSQL 복구</h4>{/* DB 복구의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        <div className="recovery-watch">{/* DB 복구 영역을 배치한다 */}
          {watcher && <span className={`badge tag ${watcher.tone}`} role="status"><StatusMark tone={watcher.tone} />{watcher.label}</span>}{/* 표시 조건에 맞는 DB 복구 내용만 렌더링한다 */}
          {updatedAt && <time className="mono" dateTime={updatedAt} title="최근 DB 복구 기록 (KST)">{formatTime(Date.parse(updatedAt))} KST</time>}{/* 표시 조건에 맞는 DB 복구 내용만 렌더링한다 */}
          <a className="btn btn-outline ops-button" href={incidentHref(false, status?.incident_id)}><Activity size={15} aria-hidden="true" />장애 타임라인</a>{/* ‘장애 타임라인’ 링크를 표시한다 */}
        </div>{/* DB 복구 영역을 닫는다 */}
      </header>{/* DB 복구 머리글을 닫는다 */}
      <div className="recovery-route">{/* DB 복구 영역을 배치한다 */}
        <RecoveryNode title="운영 DB" node={primary} id={scope?.primary_id} onSelect={onSelect} />{/* DB 복구에서 RecoveryNode를 렌더링한다 */}
        <ArrowRight size={16} aria-hidden="true" />{/* DB 복구의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        <RecoveryNode title="복구 DB" node={target} onSelect={onSelect} />{/* DB 복구에서 RecoveryNode를 렌더링한다 */}
      </div>{/* DB 복구 영역을 닫는다 */}
      <ol className="recovery-stages" aria-label="복구 단계" aria-live="polite">{/* DB 복구 순서 목록을 배치한다 */}
        {([['백업 복원', restore], ['사설 DNS', dns], ['FastAPI 연결', app]] as const).map(([label, state]) => ( /* DB 복구에서 사용할 콜백의 입력과 동작을 지정한다 */
          <li key={label}><span>{label}</span><strong className={`badge tag ${state.tone}`} title={label === '사설 DNS' && status?.change_id ? status.change_id : undefined}><StatusMark tone={state.tone} />{state.label}</strong></li> /* 라벨을 목록 항목에 표시한다 */
        ))}{/* RecoveryPanel의 처리 범위를 닫는다 */}
      </ol>{/* DB 복구 순서 목록을 닫는다 */}
      {proof && ( /* 표시 조건에 맞는 DB 복구 내용만 렌더링한다 */
        <div className="recovery-query" role="group" aria-label="복구 DB 연결 경로">{/* DB 복구 영역을 배치한다 */}
          <button type="button" className="edge-node-link" onClick={() => onSelect(proof.app.id)}>{proof.app.name ?? proof.app.id}<small>{proof.app.availability_zone}</small></button>{/* DB 복구 작업 버튼을 화면에 배치한다 */}
          <ArrowRight size={14} aria-hidden="true" />{/* DB 복구의 장식 요소를 화면 읽기 순서에서 뺀다 */}
          <button type="button" className="edge-node-link" onClick={() => onSelect(proof.database.id)}>{proof.database.name ?? proof.database.id}<small>{proof.database.availability_zone}</small></button>{/* DB 복구 작업 버튼을 화면에 배치한다 */}
          <time className="mono" dateTime={proof.at} title="DB 조회 요청 시각 (KST)">{formatTime(Date.parse(proof.at))} KST</time>{/* DB 복구 시각을 배치한다 */}
        </div> /* DB 복구 영역을 닫는다 */
      )}{/* RecoveryPanel의 처리 범위를 닫는다 */}
      {(incidentId || manualRuns.length > 0) && <section className="recovery-operations" aria-labelledby="recovery-operations-title">{/* 표시 조건에 맞는 DB 복구 내용만 렌더링한다 */}
        <h5 id="recovery-operations-title">Ansible 복구 단계</h5>{/* DB 복구 h5를 배치한다 */}
        <div className="operation-run-list">{/* DB 복구 영역을 배치한다 */}
          <OperationRunFeed state={operations} />{/* DB 복구에서 OperationRunFeed를 렌더링한다 */}
          {incidentId && <section className="operation-run-group" aria-label="사고 연동 실행">{/* 표시 조건에 맞는 DB 복구 내용만 렌더링한다 */}
            <h6>사고 연동 실행</h6>{/* ‘사고 연동 실행’ h6를 표시한다 */}
            <OperationRunList runs={automatedRuns} /* DB 복구에서 OperationRunList을 렌더링한다 */
              emptyLabel={operations.checkedAt !== undefined ? '이 사고와 복구 대상에 연결된 Ansible 실행 기록이 없습니다.' : undefined} />{/* 비어 있는 라벨을 하위 컴포넌트에 전달한다 */}
          </section>}{/* DB 복구 구역을 닫는다 */}
          {manualRuns.length > 0 && <section className="operation-run-group" aria-label="수동 실행">{/* 표시 조건에 맞는 DB 복구 내용만 렌더링한다 */}
            <h6>수동 실행</h6>{/* ‘수동 실행’ h6를 표시한다 */}
            <OperationRunList runs={manualRuns} />{/* DB 복구에서 OperationRunList을 렌더링한다 */}
          </section>}{/* DB 복구 구역을 닫는다 */}
        </div>{/* DB 복구 영역을 닫는다 */}
      </section>}{/* DB 복구 구역을 닫는다 */}
      {status && <footer>{/* 표시 조건에 맞는 DB 복구 내용만 렌더링한다 */}
        <code title={status.endpoint}>{status.endpoint}</code>{/* status.endpoint을 코드 표시에 표시한다 */}
        <span className="mono" title={status.backup_id}>백업 {status.backup_id.slice(0, 8)}</span>{/* DB 복구 문구를 배치한다 */}
        {status.backup_created_at && Number.isFinite(Date.parse(status.backup_created_at)) && ( /* 표시 조건에 맞는 DB 복구 내용만 렌더링한다 */
          <time dateTime={status.backup_created_at} title="백업 생성 시각 (KST)">{formatDateTime(Date.parse(status.backup_created_at))} KST</time> /* DB 복구 시각을 배치한다 */
        )}{/* RecoveryPanel의 처리 범위를 닫는다 */}
      </footer>}{/* DB 복구 바닥글을 닫는다 */}
      {error && <p className="live-empty" role="status">{error}</p>}{/* 표시 조건에 맞는 DB 복구 내용만 렌더링한다 */}
    </section> /* DB 복구 구역을 닫는다 */
  ) /* RecoveryPanel의 인수 구성을 마친다 */
} /* RecoveryPanel의 처리 범위를 닫는다 */
