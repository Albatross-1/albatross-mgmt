import { usePageVisible } from '../../observations/visibility' /* 작업 기록에 필요한 visibility 모듈을 불러온다 */
import { Check, Clock3, SkipForward, Unplug, X } from 'lucide-react' /* 작업 기록에 쓸 아이콘을 선택한다 */
import { useEffect, useState } from 'react' /* 작업 기록에 필요한 React 기능을 불러온다 */
import { ResourceMark } from '../../components/visuals' /* 작업 기록에 필요한 visuals 모듈을 불러온다 */
import { currentOperationRuns, emptyOperationRunState, latestOperationSteps, pollOperationRuns } from './operationRuns' /* 작업 기록에 필요한 operationRuns 모듈을 불러온다 */
import type { OperationEvent, OperationRun, OperationRunState } from './operationRuns' /* operationRuns에서 타입 정보만 가져온다 */
import { formatDateTimeWithSeconds, formatTime } from '../../utils/time' /* 작업 기록에 필요한 time 모듈을 불러온다 */

const stepNames: Record<string, string> = { /* 작업 기록의 단계 이름 목록을 정한다 */
  preflight: '사전 확인', /* preflight 값에 표시할 문구를 연결한다 */
  prepare_hosts: '서버 준비', /* prepare_hosts 값에 표시할 문구를 연결한다 */
  telegraf: 'Telegraf', /* telegraf 항목에 대응하는 값을 지정한다 */
  scap: 'OpenSCAP', /* scap 항목에 대응하는 값을 지정한다 */
  postgresql: 'PostgreSQL', /* PostgreSQL 항목에 대응하는 값을 지정한다 */
  fastapi: 'FastAPI', /* fastapi 항목에 대응하는 값을 지정한다 */
  nginx: 'Nginx', /* Nginx 항목에 대응하는 값을 지정한다 */
  initial_backup: '초기 백업', /* 초기 백업 값에 표시할 문구를 연결한다 */
  restore: '백업 복원', /* 복원 값에 표시할 문구를 연결한다 */
} /* 작업 기록의 처리 범위를 닫는다 */

const markers = { /* 작업 기록의 markers을 정한다 */
  running: { Icon: Clock3, label: '진행 중', tone: 'blue' }, /* 실행 중인 값에 표시할 문구를 연결한다 */
  succeeded: { Icon: Check, label: '완료', tone: 'good' }, /* succeeded 값에 표시할 문구를 연결한다 */
  failed: { Icon: X, label: '실패', tone: 'bad' }, /* 실패 값에 표시할 문구를 연결한다 */
  skipped: { Icon: SkipForward, label: '건너뜀', tone: 'muted' }, /* skipped 값에 표시할 문구를 연결한다 */
} satisfies Record<OperationEvent['status'], unknown> /* 작업 기록의 처리 단계를 마친다 */

export function useOperationRuns(vpcId?: string): OperationRunState { /* 작업 기록에서 operation_runs을 관리한다 */
  const visible = usePageVisible() /* 작업 기록에서 표시 여부를 관리할 훅을 호출한다 */
  const [state, setState] = useState<{ vpcId: string; value: OperationRunState }>() /* 상태를 화면 상태로 두고 갱신 함수를 받는다 */
  useEffect(() => { /* 작업 기록 상태와 외부 동작을 동기화한다 */
    setState(undefined) /* 상태를 새 상태로 갱신한다 */
    if (visible && vpcId) return pollOperationRuns(vpcId, (value) => setState({ vpcId, value })) /* 표시 여부 조건에 해당하면 여기서 결과를 반환한다 */
  }, [vpcId, visible]) /* 작업 기록에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  return state && state.vpcId === vpcId ? state.value : emptyOperationRunState /* 작업 기록의 조건 충족 여부를 반환한다 */
} /* useOperationRuns의 처리 범위를 닫는다 */

function RunMark({ status, run = false }: { status: OperationEvent['status']; run?: boolean }) { /* 작업 기록의 RunMark을 화면에 구성한다 */
  const { Icon, label, tone } = markers[status] /* 지정한 위치에서 아이콘을 읽는다 */
  return <span className={'badge tag operation-mark ' + tone} role="img" aria-label={run ? 'Ansible 실행 ' + label : label} title={label}>{/* 작업 기록 문구를 배치한다 */}
    <Icon size={15} aria-hidden="true" />{/* 작업 기록의 장식 요소를 화면 읽기 순서에서 뺀다 */}
  </span> /* 작업 기록 문구를 닫는다 */
} /* RunMark의 처리 범위를 닫는다 */

function OperationTime({ at, full = false }: { at: string; full?: boolean }) { /* 작업 기록의 OperationTime를 화면에 구성한다 */
  const timestamp = Date.parse(at) /* parse 호출 결과를 기록 시각 값으로 사용한다 */
  return <time className="mono" dateTime={at} title={formatDateTimeWithSeconds(timestamp) + ' KST'}>{/* 작업 기록 시각을 배치한다 */}
    {full ? formatDateTimeWithSeconds(timestamp) : formatTime(timestamp)} KST
  </time> /* 1행 기록 시각을 작업 기록 본문에 포함한다 · 작업 기록 시각을 닫는다 */
} /* OperationTime의 처리 범위를 닫는다 */

export function OperationRunFeed({ state }: { state: OperationRunState }) { /* 작업 기록의 OperationRunFeed를 화면에 구성한다 */
  const status = state.disconnected ? { label: 'Ansible 실행 기록 업데이트 끊김', tone: 'bad' as const, icon: Unplug } /* 조건에 맞춰 상태를 선택한다 */
    : state.checkedAt === undefined ? { label: 'Ansible 실행 기록 조회 중', tone: 'blue' as const } : undefined /* 작업 기록 조건이 거짓일 때 사용할 값을 정한다 */
  return <div className="operation-feed">{/* 작업 기록 영역을 배치한다 */}
    <span className="visually-hidden" role="status">{status?.label}</span>{/* 상태를 문구에 표시한다 */}
    {status && <ResourceMark status={status} />}{/* 표시 조건에 맞는 작업 기록 내용만 렌더링한다 */}
    {state.checkedAt !== undefined && <span>최근 확인 <OperationTime at={new Date(state.checkedAt).toISOString()} full /></span>}{/* 표시 조건에 맞는 작업 기록 내용만 렌더링한다 */}
  </div> /* 작업 기록 영역을 닫는다 */
} /* OperationRunFeed의 처리 범위를 닫는다 */

export function OperationRunList({ runs, emptyLabel }: { runs: readonly OperationRun[]; emptyLabel?: string }) { /* 작업 기록의 OperationRunList을 화면에 구성한다 */
  const current = currentOperationRuns(runs) /* currentOperationRuns 호출 결과를 현재 값으로 사용한다 */
  if (!current.length) return emptyLabel ? <p className="subtle">{emptyLabel}</p> : null /* current.length 조건에 해당하면 여기서 결과를 반환한다 */
  return <div className="operation-runs">{/* 작업 기록 영역을 배치한다 */}
    {current.map((run) => ( /* 현재를 순서대로 화면에 표시한다 */
      <section key={run.run_id} className="operation-run" aria-label={run.inventory_set + ' 실행 ' + run.run_id}>{/* 작업 기록 구역을 배치한다 */}
        <header>{/* 작업 기록 머리글을 배치한다 */}
          <div><strong>{run.inventory_set}</strong><code>실행 ID {run.run_id}</code></div>{/* 작업 기록 영역을 배치한다 */}
          <div className="operation-run-time"><RunMark status={run.status} run /><OperationTime at={run.updated_at} full /></div>{/* 작업 기록 영역을 배치한다 */}
        </header>{/* 작업 기록 머리글을 닫는다 */}
        {run.events.length > 0 ? <ol className="operation-steps">{/* 표시 조건에 맞는 작업 기록 내용만 렌더링한다 */}
          {latestOperationSteps(run.events).map((event) => <li key={event.step}>{/* 작업 기록에서 사용할 콜백의 입력과 동작을 지정한다 */}
            <RunMark status={event.status} />{/* 작업 기록에서 RunMark을 렌더링한다 */}
            <div><strong>{Object.hasOwn(stepNames, event.step) ? stepNames[event.step] : event.step}</strong>{/* 작업 기록 영역을 배치한다 */}
              {event.node_id && <code>{event.node_id}</code>}{/* 표시 조건에 맞는 작업 기록 내용만 렌더링한다 */}
              {event.evidence && <p>{event.evidence}</p>}{/* 표시 조건에 맞는 작업 기록 내용만 렌더링한다 */}
            </div>{/* 작업 기록 영역을 닫는다 */}
            <OperationTime at={event.observed_at} />{/* 작업 기록에서 OperationTime를 렌더링한다 */}
          </li>)}{/* 작업 기록 목록 항목을 닫는다 */}
        </ol> : <p className="subtle">기록된 단계가 없습니다.</p>}{/* 작업 기록 순서 목록을 닫는다 */}
      </section> /* 작업 기록 구역을 닫는다 */
    ))}{/* OperationRunList의 처리 범위를 닫는다 */}

  </div> /* 작업 기록 영역을 닫는다 */
} /* OperationRunList의 처리 범위를 닫는다 */
