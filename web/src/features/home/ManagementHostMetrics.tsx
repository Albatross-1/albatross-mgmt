import { managementFetch } from '../../api/client.ts' /* 관리 VM 지표에 필요한 client.ts 모듈을 불러온다 */
import { startPolling } from '../../observations/polling' /* 관리 VM 지표에 필요한 polling 모듈을 불러온다 */
import { Cpu, MemoryStick, Server } from 'lucide-react' /* 관리 VM 지표에 쓸 아이콘을 선택한다 */
import { useEffect, useState } from 'react' /* 관리 VM 지표에 필요한 React 기능을 불러온다 */
import { formatMetric } from '../monitoring/metricFormat' /* 관리 VM 지표에 필요한 metricFormat 모듈을 불러온다 */
import { formatTime } from '../../utils/time' /* 관리 VM 지표에 필요한 time 모듈을 불러온다 */
import { ResourceMark } from '../../components/visuals' /* 관리 VM 지표에 필요한 visuals 모듈을 불러온다 */

type HostSnapshot = { /* 관리 VM 지표에서 사용할 HostSnapshot 타입을 정의한다 */
  status: 'ready' | 'warming_up' | 'unavailable' /* 상태 항목에 대응하는 값을 지정한다 */
  observed_at: string | null /* 관측 시각 항목에 대응하는 값을 지정한다 */
  cpu_percent: number | null /* cpu_percent 항목에 대응하는 값을 지정한다 */
  memory_used_bytes: number | null /* memory_used_bytes 항목에 대응하는 값을 지정한다 */
  memory_total_bytes: number | null /* memory_total_bytes 항목에 대응하는 값을 지정한다 */
} /* HostSnapshot의 처리 범위를 닫는다 */

const memorySize = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 }) /* 관리 VM 지표의 메모리 크기를 정한다 */
function gib(bytes: number | null) { /* bytes을 받아 관리 VM 지표의 gib 작업을 처리한다 */
  return bytes === null ? '미확인' : memorySize.format(bytes / 2 ** 30) + ' GiB' /* 관리 VM 지표의 조건 충족 여부를 반환한다 */
} /* gib의 처리 범위를 닫는다 */

async function readHost(signal: AbortSignal): Promise<HostSnapshot> { /* 관리 VM 지표에서 호스트를 읽는다 */
  const response = await managementFetch('/api/metrics/management-host', { signal }) /* 비동기 작업을 마친 뒤 응답을 받는다 */
  if (!response.ok) throw new Error('관리 VM 지표 조회 불가') /* HTTP 응답이 성공 범위인지 확인한다 */
  const value = await response.json() /* 비동기 작업을 마친 뒤 값을 받는다 */
  if (!['ready', 'warming_up', 'unavailable'].includes(value?.status)) throw new Error('관리 VM 지표 응답 오류') /* 준비 여부 조건이 성립하지 않는 경우를 처리한다 */
  const number = (input: unknown, min: number, max = Number.MAX_SAFE_INTEGER) => /* 관리 VM 지표에서 사용할 number 함수를 정의한다 */
    typeof input === 'number' && Number.isFinite(input) && input >= min && input <= max ? input : null /* 관리 VM 지표 값과 기대값을 비교한다 */
  const total = number(value.memory_total_bytes, 1) /* number 호출 결과를 합계 값으로 사용한다 */
  return { /* 관리 VM 지표 처리 결과를 호출부에 반환한다 */
    status: value.status, /* 상태 항목에 대응하는 값을 지정한다 */
    observed_at: typeof value.observed_at === 'string' && Number.isFinite(Date.parse(value.observed_at)) ? value.observed_at : null, /* 관측 시각 항목에 대응하는 값을 지정한다 */
    cpu_percent: number(value.cpu_percent, 0, 100), /* cpu_percent 항목에 대응하는 값을 지정한다 */
    memory_used_bytes: total === null ? null : number(value.memory_used_bytes, 0, total), /* memory_used_bytes 항목에 대응하는 값을 지정한다 */
    memory_total_bytes: total, /* memory_total_bytes 항목에 대응하는 값을 지정한다 */
  } /* readHost의 처리 범위를 닫는다 */
} /* readHost의 처리 범위를 닫는다 */

const unavailable: HostSnapshot = { status: 'unavailable', observed_at: null, cpu_percent: null, memory_used_bytes: null, memory_total_bytes: null } /* 관리 VM 지표의 unavailable를 정한다 */

export function ManagementHostMetrics() { /* 관리 VM 지표의 ManagementHostMetrics을 화면에 구성한다 */
  const [snapshot, setSnapshot] = useState<HostSnapshot>() /* 스냅샷을 화면 상태로 두고 갱신 함수를 받는다 */
  const [delayed, setDelayed] = useState(false) /* delayed를 화면 상태로 두고 갱신 함수를 받는다 */
  useEffect(() => { /* 관리 VM 지표 상태와 외부 동작을 동기화한다 */
    return startPolling(async (signal) => { /* startPolling 호출 결과를 반환한다 */
      try { /* 관리 VM 지표 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const value = await readHost(AbortSignal.any([signal, AbortSignal.timeout(8_000)])) /* 비동기 작업을 마친 뒤 값을 받는다 */
        if (!signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          setDelayed(value.status === 'unavailable') /* Delayed를 새 상태로 갱신한다 */
          setSnapshot((previous) => value.status === 'unavailable' && previous?.status === 'ready' ? previous : value) /* 스냅샷을 새 상태로 갱신한다 */
        } /* ManagementHostMetrics의 처리 범위를 닫는다 */
      } catch { /* 관리 VM 지표에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          setDelayed(true) /* Delayed를 새 상태로 갱신한다 */
          setSnapshot((previous) => previous?.status === 'ready' ? previous : unavailable) // 지연 시 마지막 정상 수치만 유지한다.
        } /* ManagementHostMetrics의 처리 범위를 닫는다 */
      } /* ManagementHostMetrics의 처리 범위를 닫는다 */
      return 5_000 /* 5_000를 호출부에 반환한다 */
    }).stop /* ManagementHostMetrics의 처리 단계를 마친다 */
  }, []) /* 관리 VM 지표에서 같은 작업을 매번 다시 만들지 않는다 */

  const cpu = snapshot?.cpu_percent ?? null /* 관리 VM 지표의 CPU를 정한다 */
  const used = snapshot?.memory_used_bytes ?? null /* 관리 VM 지표의 used를 정한다 */
  const total = snapshot?.memory_total_bytes ?? null /* 관리 VM 지표의 합계를 정한다 */
  const observed = snapshot?.observed_at
  const waiting = !snapshot || snapshot.status === 'warming_up'
  const waitingLabel = snapshot ? '첫 수집 대기' : '지표 조회 중'
  // 첫 응답을 기다리는 동안에는 조회 실패나 0으로 오해할 수 있는 값을 넣지 않는다.
  const missingValue = waiting
    ? <span className="home-host-skeleton" aria-hidden="true"><i /><i /></span>
    : <span className="subtle">미확인</span>
  return <section className="card panel home-host" aria-labelledby="home-host-title">{/* 관리 VM 지표 구역을 배치한다 */}
    <header className="home-host-heading">{/* 관리 VM 지표 머리글을 배치한다 */}
      <div><Server size={19} aria-hidden="true" /><h2 id="home-host-title">관리 VM</h2></div>{/* ‘관리 VM’ 영역을 표시한다 */}
      <div className="home-host-time">{/* 관리 VM 지표 영역을 배치한다 */}
        {waiting ? <span role="status">
          <span aria-hidden="true"><ResourceMark status={{ label: waitingLabel, tone: 'blue' }} /></span>{waitingLabel}
        </span> : snapshot.status === 'unavailable' ? <span role="status">지표 조회 실패 · 자동 재시도 중</span>
          : delayed ? <span role="status">최근 자료 표시 중</span> : null}
        {observed ? <time dateTime={observed}>최근 수집 {formatTime(Date.parse(observed))} KST</time>
          : snapshot?.status === 'ready' && <span>수집 시각 미확인</span>}
      </div>{/* 관리 VM 지표 영역을 닫는다 */}
    </header>{/* 관리 VM 지표 머리글을 닫는다 */}
    <dl className="home-host-readings" aria-busy={waiting}>{/* 관리 VM 지표 설명 목록을 배치한다 */}
      <div>{/* 관리 VM 지표 영역을 배치한다 */}
        <dt><Cpu size={16} aria-hidden="true" />CPU 사용률</dt>{/* 관리 VM 지표의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        <dd>{cpu === null ? missingValue : <><strong>{formatMetric(cpu, '%')}</strong>
          <meter min={0} max={100} value={cpu} aria-label="CPU 사용률" /></>}</dd>{/* 관리 VM 지표 meter을 배치한다 */}
      </div>{/* 관리 VM 지표 영역을 닫는다 */}
      <div>{/* 관리 VM 지표 영역을 배치한다 */}
        <dt><MemoryStick size={16} aria-hidden="true" />RAM 사용량</dt>{/* 관리 VM 지표의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        <dd>{used === null ? missingValue : <strong>{gib(used)}</strong>}{used !== null && total !== null && <small> / {gib(total)}</small>}
          {used !== null && total !== null && <meter min={0} max={total} value={used} aria-label="RAM 사용량" /* 표시 조건에 맞는 관리 VM 지표 내용만 렌더링한다 */
            aria-valuetext={gib(used) + ' / ' + gib(total)} />}</dd>{/* 관리 VM 지표에서 접근성 상태를 보조 기기에 전달한다 */}
      </div>{/* 관리 VM 지표 영역을 닫는다 */}
    </dl>{/* 관리 VM 지표 설명 목록을 닫는다 */}
  </section> /* 관리 VM 지표 구역을 닫는다 */
} /* ManagementHostMetrics의 처리 범위를 닫는다 */
