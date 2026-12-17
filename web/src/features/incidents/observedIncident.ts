import { formatDateTimeWithSeconds } from '../../utils/time.ts' /* 장애 관측에 필요한 time.ts 모듈을 불러온다 */

export const observedNames = { incident: '실제 장애', telemetry: '수집 이상', planned: '정상 작업' } /* 장애 관측의 관측 이름 목록을 정한다 */
export type ObservedCategory = keyof typeof observedNames /* 장애 관측에서 사용할 ObservedCategory 타입을 정의한다 */
const reasons = { /* 장애 관측의 reasons을 정한다 */
  stopped: 'EC2 중지', terminated: 'EC2 종료', missing: '목록에서 사라짐 · 종료 미확인', /* stopped 값에 표시할 문구를 연결한다 */
  instance_impaired: '인스턴스 상태 검사 실패', system_impaired: 'AWS 시스템 검사 실패', /* instance_impaired 값에 표시할 문구를 연결한다 */
  checks_ok: 'EC2 상태 검사 통과', down: '서비스 응답 실패', up: '서비스 응답 정상', /* checks_ok 값에 표시할 문구를 연결한다 */
  scrape_failed: '수집 대상 응답 실패', scrape_ok: '수집 대상 응답 정상', /* scrape_failed 값에 표시할 문구를 연결한다 */
  link_down: '모니터링 연결 끊김', link_ok: '모니터링 연결 복구', /* link_down 값에 표시할 문구를 연결한다 */
} /* 장애 관측의 처리 범위를 닫는다 */
type Evidence = { at: string; code: keyof typeof reasons; source: string } /* 장애 관측에서 사용할 Evidence 타입을 정의한다 */
type Load = { peak: number; sustained: boolean; samples: number; last_at: string } /* 장애 관측에서 사용할 Load 타입을 정의한다 */
export type ObservedRecord = { /* 장애 관측에서 사용할 ObservedRecord 타입을 정의한다 */
  id: string; stack_id: string; vpc_id: string; region: string; instance_id: string; name: string; az: string /* ID 항목에 대응하는 값을 지정한다 */
  role: string; signal: string; category: ObservedCategory; phase: 'open' | 'terminated' | 'planned' | 'recovered' /* 역할 항목에 대응하는 값을 지정한다 */
  detected_at: string; updated_at: string; recovered_at: string | null; events: Evidence[] /* 감지 시각 항목에 대응하는 값을 지정한다 */
  pressure: { cpu?: Load; memory?: Load } /* pressure 항목에 대응하는 값을 지정한다 */
} /* ObservedRecord의 처리 범위를 닫는다 */
export type ObservedHistory = { /* 장애 관측에서 사용할 ObservedHistory 타입을 정의한다 */
  records: ObservedRecord[]; limited?: boolean; last_poll?: string | null; loading?: boolean; error?: boolean /* 기록 목록 항목에 대응하는 값을 지정한다 */
} /* ObservedHistory의 처리 범위를 닫는다 */

export function validHistory(value: ObservedHistory & { stack_id: string; vpc_id: string | null }, /* 값을 받아 장애 관측의 validHistory 작업을 처리한다 */
                             stack: string, vpc: string | null) { /* 스택 항목에 대응하는 값을 지정한다 */
  return value?.stack_id === stack && value.vpc_id === vpc && Array.isArray(value.records) /* 장애 관측의 조건 충족 여부를 반환한다 */
    && value.records.every(item => item.stack_id === stack && (!vpc || item.vpc_id === vpc) /* value.records.every 조건도 함께 만족해야 한다 */
      && Object.hasOwn(observedNames, item.category) && item.events?.length > 0 /* Object.hasOwn 조건도 함께 만족해야 한다 */
      && item.events.every(event => Object.hasOwn(reasons, event.code) && Number.isFinite(Date.parse(event.at))) /* item.events.every 조건도 함께 만족해야 한다 */
      && Number.isFinite(Date.parse(item.updated_at))) /* Number.isFinite 조건도 함께 만족해야 한다 */
} /* validHistory의 처리 범위를 닫는다 */

export function reason(event: Evidence) { /* 이벤트를 받아 장애 관측의 reason 작업을 처리한다 */
  return reasons[event.code] /* 장애 관측 처리 결과를 호출부에 반환한다 */
} /* reason의 처리 범위를 닫는다 */
export const time = (value: string) => formatDateTimeWithSeconds(Date.parse(value)) /* 장애 관측에서 사용할 시각 함수를 정의한다 */

export function describe(item: ObservedRecord) { /* 항목을 받아 장애 관측의 describe 작업을 처리한다 */
  const first = item.events[0] /* 지정한 위치에서 첫을 읽는다 */
  const last = item.events[item.events.length - 1] /* 항목 수를 읽어 마지막 계산에 쓴다 */
  const target = item.signal === 'ec2' ? (item.role === 'monitoring' ? '모니터링 서버' : 'EC2') /* 대상 값을 결정할 조건을 비교한다 */
    : item.signal === 'monitor_link' ? '모니터링' : item.signal /* 장애 관측 조건이 거짓일 때 사용할 값을 정한다 */
  const event = item.phase === 'recovered' ? first : last /* 이벤트 값을 결정할 조건을 비교한다 */
  const title = reason(event).startsWith(target) ? reason(event) : target + ' · ' + reason(event) /* 조건에 맞춰 제목을 선택한다 */
  const state = item.phase === 'planned' ? '계획된 작업' : item.phase === 'terminated' ? '재구성 필요' /* 상태 값을 결정할 조건을 비교한다 */
    : item.phase === 'recovered' ? reason(last) : '복구 미확인' /* 장애 관측 조건이 거짓일 때 사용할 값을 정한다 */
  const labels = { cpu: 'CPU', memory: '메모리' } /* 장애 관측의 라벨 목록을 정한다 */
  const loads = (Object.keys(labels) as (keyof typeof labels)[]).flatMap(key => { /* 장애 관측에서 사용할 loads 함수를 정의한다 */
    const measure = item.pressure[key] /* 지정한 위치에서 measure를 읽는다 */
    return measure ? [{ ...measure, label: labels[key] }] : [] /* 장애 관측 처리 결과를 호출부에 반환한다 */
  }) /* describe의 처리 범위를 닫는다 */
  const high = loads.filter(value => value.sustained).map(value => value.label).join('·') /* high 조건에 맞는 항목만 남긴다 */
  const suspected = high ? high + (['stopped', 'terminated', 'missing'].includes(first.code) /* 조건에 맞춰 suspected를 선택한다 */
    ? ' 고부하 관측' : ' 과부하 의심') : '' /* 장애 관측 조건이 참일 때 사용할 값을 정한다 */
  const usage = loads.map(load => load.label + ' 최고 ' + load.peak + '% (' + load.samples + '회)').join(' · ') /* 각 항목을 변환해 사용량을 만든다 */
  const cause = item.category === 'incident' && first.code === 'down' /* cause 값을 결정할 조건을 비교한다 */
    ? '원인 미확정 · 서비스 응답 실패만으로는 프로세스 종료 여부를 알 수 없습니다.' : undefined /* 장애 관측 조건이 참일 때 사용할 값을 정한다 */
  return { title, state, target, suspected, usage, cause } /* 장애 관측 처리 결과를 호출부에 반환한다 */
} /* describe의 처리 범위를 닫는다 */

export function observedRows(item: ObservedRecord) { /* 항목을 받아 장애 관측의 observedRows 작업을 처리한다 */
  const { target, state, suspected, usage, cause } = describe(item) /* describe 호출 결과를 대상 값으로 사용한다 */
  const rows = [ /* 장애 관측의 조회한 행을 정한다 */
    ['유형', observedNames[item.category]], ['서버', item.name + ' · ' + item.instance_id], /* ‘유형’ 문구를 장애 관측에 포함한다 */
    ['위치', [item.region, item.az, item.vpc_id].filter(Boolean).join(' · ')], /* ‘위치’ 문구를 장애 관측에 포함한다 */
    ['대상', target], ['결과', state], ['최초 관측', time(item.detected_at)], /* ‘대상’ 문구를 장애 관측에 포함한다 */
  ] /* observedRows의 값 구성을 마친다 */
  if (item.category === 'incident') { /* item.category 값이 비교 기준과 일치하는지 확인한다 */
    if (cause) rows.push(['중단 원인', cause]) /* cause 조건에 따라 장애 관측 처리를 나눈다 */
    rows.push(['직전 90초', usage || '사용률 자료 없음']) /* 조회한 행에 항목을 추가한다 */
    if (suspected) rows.push(['부하 근거', suspected + ' · 90% 이상 3회 연속 관측, 원인 미확정']) /* suspected 조건에 따라 장애 관측 처리를 나눈다 */
  } /* observedRows의 처리 범위를 닫는다 */
  for (const event of item.events) rows.push([time(event.at), reason(event) + ' · ' + event.source]) /* 장애 관측에서 이벤트를 하나씩 처리한다 */
  return rows /* 조회한 행을 호출부에 반환한다 */
} /* observedRows의 처리 범위를 닫는다 */
