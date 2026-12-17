import { usePageVisible } from '../../observations/visibility' /* 모의 장애 이력에 필요한 visibility 모듈을 불러온다 */
import { managementFetch } from '../../api/client.ts' /* 모의 장애 이력에 필요한 client.ts 모듈을 불러온다 */
import { ArrowRight, ArrowRightLeft, Check, Clock3, TriangleAlert } from 'lucide-react' /* 모의 장애 이력에 쓸 아이콘을 선택한다 */
import { useEffect, useState } from 'react' /* 모의 장애 이력에 필요한 React 기능을 불러온다 */
import { workloadNames } from './FailoverDemo' /* 모의 장애 이력에 필요한 FailoverDemo 모듈을 불러온다 */
import { titles } from './demoRecords' /* 모의 장애 이력에 필요한 demoRecords 모듈을 불러온다 */
import type { DemoEvent } from './demoRecords' /* demoRecords에서 타입 정보만 가져온다 */
import { formatDateTimeWithSeconds } from '../../utils/time' /* 모의 장애 이력에 필요한 time 모듈을 불러온다 */

export type DemoHistory = { events: DemoEvent[]; error?: boolean; loading?: boolean } /* 모의 장애 이력에서 사용할 DemoHistory 타입을 정의한다 */

export function DemoObservation({ event, currentVpcId, onSelect }: { event: DemoEvent; currentVpcId?: string | null; onSelect: () => void }) { /* 모의 장애 이력의 DemoObservation을 화면에 구성한다 */
  const { kind } = event /* 모의 장애 이력의 유형을 정한다 */
  const style = kind === 'service_down' || kind === 'ec2_down' || kind === 'failed' ? { tone: 'bad', Icon: TriangleAlert } /* 스타일 값을 결정할 조건을 비교한다 */
    : kind === 'service_up' || kind === 'web_rejoined' || kind === 'api_rejoined' || kind === 'db_replica_rejoined' || kind === 'db_primary_returned' || kind === 'completed' /* 모의 장애 이력 조건이 거짓일 때 사용할 값을 정한다 */
      ? { tone: 'good', Icon: Check } /* 모의 장애 이력 조건이 참일 때 사용할 값을 정한다 */
      : kind === 'other_response' || kind === 'db_promoted' || kind === 'db_writer_verified' ? { tone: 'blue', Icon: ArrowRightLeft } /* 모의 장애 이력 조건이 거짓일 때 사용할 값을 정한다 */
        : { tone: 'blue', Icon: Clock3 } /* 모의 장애 이력 조건이 거짓일 때 사용할 값을 정한다 */
  const at = Date.parse(event.observed_at) /* parse 호출 결과를 시각 값으로 사용한다 */
  const alternative = kind === 'other_response' ? event.response?.node : event.standby ?? event.db_write?.node /* alternative 값을 결정할 조건을 비교한다 */
  return <li className="availability-row">{/* 모의 장애 이력 목록 항목을 배치한다 */}
    <span className={`alert-icon ${style.tone}`}><style.Icon size={16} aria-hidden="true" /></span>{/* 모의 장애 이력의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    <div className="availability-event">{/* 모의 장애 이력 영역을 배치한다 */}
      <div className="availability-event-title">{/* 모의 장애 이력 영역을 배치한다 */}
        <button type="button" className="sr-link" onClick={onSelect}>{titles[kind]}</button><span className="app-environment is-demo">모의 사고</span>{/* ‘모의 사고’ 버튼을 표시한다 */}
        <span className="availability-event-target">{event.target.name} · {event.target.zone}{alternative && <>{/* event.target.name를 문구에 표시한다 */}
          <ArrowRight size={13} role="img" aria-label="에서" />{alternative.name} · {alternative.zone}{/* 모의 장애 이력에서 ArrowRight을 렌더링한다 */}
        </>}</span>{/* 모의 장애 이력에서 여러 요소를 추가 태그 없이 묶는다 */}
      </div>{/* 모의 장애 이력 영역을 닫는다 */}
      <small>{workloadNames[event.workload ?? 'web']} {event.action === 'service' ? '서비스 시연' : 'EC2 시연'}{/* 모의 장애 이력 보조 설명을 배치한다 */}
        {currentVpcId && event.vpc_id && event.vpc_id !== currentVpcId && <> · 이전 VPC <code>{event.vpc_id}</code></>}{/* 표시 조건에 맞는 모의 장애 이력 내용만 렌더링한다 */}
        {event.response && <> · HTTP {event.response.http_status}</>}{/* 표시 조건에 맞는 모의 장애 이력 내용만 렌더링한다 */}
        {event.db_write && <> · {event.db_write.via.name} 경유 · 임시 쓰기와 롤백</>}{/* 표시 조건에 맞는 모의 장애 이력 내용만 렌더링한다 */}
        {event.monitor_zone && <> · {event.monitor_zone}</>}{/* 표시 조건에 맞는 모의 장애 이력 내용만 렌더링한다 */}
        {event.message && <> · {event.message}</>}{/* 표시 조건에 맞는 모의 장애 이력 내용만 렌더링한다 */}
      </small>{/* 모의 장애 이력 보조 설명을 닫는다 */}
    </div>{/* 모의 장애 이력 영역을 닫는다 */}
    <time className="mono" dateTime={event.observed_at} >{formatDateTimeWithSeconds(at)}</time>{/* 모의 장애 이력 시각을 배치한다 */}
  </li> /* 모의 장애 이력 목록 항목을 닫는다 */
} /* DemoObservation의 처리 범위를 닫는다 */

export function useDemoHistory(stackId?: string, vpcId?: string, revision = 0): DemoHistory { /* 모의 장애 이력에서 모의 장애 이력을 관리한다 */
  const [data, setData] = useState<DemoHistory & { scope: string }>() /* 데이터를 화면 상태로 두고 갱신 함수를 받는다 */
  const scope = stackId ? `${stackId}:${vpcId ?? ''}` : undefined /* 조건에 맞춰 범위를 선택한다 */
  const visible = usePageVisible() /* 모의 장애 이력에서 표시 여부를 관리할 훅을 호출한다 */
  useEffect(() => { /* 모의 장애 이력 상태와 외부 동작을 동기화한다 */
    if (!stackId || !scope) return /* 모의 장애 이력의 스택 식별자 조건을 검사한다 */
    if (!visible) return /* 표시 여부 조건이 성립하지 않는 경우를 처리한다 */
    const requestScope = scope /* 모의 장애 이력의 요청 범위를 정한다 */
    const path = `/api/stacks/${encodeURIComponent(stackId)}/failover-demo/timeline` /* 경로를 현재 값에 맞춰 구성한다 */
    let legacy = false /* legacy를 거짓으로 설정한다 */
    const controller = new AbortController() /* 모의 장애 이력 요청을 취소할 제어 객체를 만든다 */
    let timer: number | undefined /* let을 useDemoHistory 처리에 사용한다 */
    let available = true /* 가용을 참으로 설정한다 */
    async function poll() { /* 모의 장애 이력에서 poll 작업을 처리한다 */
      try { /* 모의 장애 이력 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const read = (url: string) => managementFetch(url, { /* 모의 장애 이력에서 사용할 read 함수를 정의한다 */
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)]) }) /* 신호 항목에 대응하는 값을 지정한다 */
        const oldPath = vpcId && path + '?' + new URLSearchParams({ vpc_id: vpcId }) /* 이전 경로 값을 결정할 조건을 비교한다 */
        let response = await read(legacy && oldPath ? oldPath : path) /* 비동기 작업을 마친 뒤 응답을 받는다 */
        if (!legacy && response.status === 422 && oldPath) { /* legacy 값이 비교 기준과 일치하는지 확인한다 */
          legacy = true /* legacy를 참으로 설정한다 */
          response = await read(oldPath) /* 비동기 작업을 마친 뒤 응답을 받는다 */
        } /* poll의 처리 범위를 닫는다 */
        if (response.status === 404 || (response.status === 422 && !vpcId)) { /* 모의 장애 이력의 VPC 식별자 조건을 검사한다 */
          available = false /* 가용을 거짓으로 설정한다 */
          if (!controller.signal.aborted) setData({ scope: requestScope, events: [] }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          return /* 모의 장애 이력 처리를 여기서 끝낸다 */
        } /* poll의 처리 범위를 닫는다 */
        if (!response.ok) throw new Error('Failover history unavailable') /* HTTP 응답이 성공 범위인지 확인한다 */
        const rows: DemoEvent[] = await response.json() /* 비동기 작업을 마친 뒤 조회한 행을 받는다 */
        if (!Array.isArray(rows) || rows.some((row) => /* Array.isArray 조건이 성립하지 않는 경우를 처리한다 */
          !row?.run_id || !row.target?.id || !['ec2', 'service'].includes(row.action) || /* 행을 poll 처리에 사용한다 */
          !Object.hasOwn(titles, row.kind) || !Number.isFinite(Date.parse(row.observed_at)))) { /* Object을 poll 처리에 사용한다 */
          throw new Error('Invalid failover history') /* 모의 장애 이력 오류를 호출한 곳에 전달한다 */
        } /* poll의 처리 범위를 닫는다 */
        if (!controller.signal.aborted) setData({ scope: requestScope, events: rows.map((row): DemoEvent => /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          row.manual_start && row.action === 'ec2' && row.kind === 'restore_requested' ? { ...row, kind: 'manual_request' } : row) /* 모의 장애 이력 값과 기대값을 비교한다 */
          .map((row) => legacy && !row.vpc_id && vpcId ? { ...row, vpc_id: vpcId } : row) /* 모의 장애 이력에서 map을 호출한다 */
          .filter((row) => !legacy || row.vpc_id === vpcId) }) /* 모의 장애 이력에서 filter을 호출한다 */
      } catch { /* 모의 장애 이력에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!controller.signal.aborted) setData((previous) => ({ scope: requestScope, events: previous?.scope === requestScope ? previous.events : [], error: true })) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } finally { /* 모의 장애 이력 성공 여부와 관계없이 마무리한다 */
        if (!controller.signal.aborted && available) timer = window.setTimeout(poll, 5_000) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } /* poll의 처리 범위를 닫는다 */
    } /* poll의 처리 범위를 닫는다 */
    void poll() /* 모의 장애 이력 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
    return () => { controller.abort(); window.clearTimeout(timer) } /* 기존 모의 장애 이력 예약을 취소해 중복 실행을 막는다 */
  }, [visible, scope, stackId, vpcId, revision]) /* 모의 장애 이력에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  return data && data.scope === scope ? data : { events: [], loading: Boolean(stackId) } /* 모의 장애 이력의 조건 충족 여부를 반환한다 */
} /* useDemoHistory의 처리 범위를 닫는다 */
