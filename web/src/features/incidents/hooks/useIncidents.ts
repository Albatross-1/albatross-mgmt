import { usePageVisible } from '../../../observations/visibility' /* 사고 조회에 필요한 visibility 모듈을 불러온다 */
import { useEffect, useState } from 'react' /* 사고 조회에 필요한 React 기능을 불러온다 */
import { getIncident, listIncidents } from '../incidentData' /* 사고 조회에 필요한 incidentData 모듈을 불러온다 */
import type { Incident, IncidentDetail } from '../incidentData' /* incidentData에서 타입 정보만 가져온다 */

type IncidentData = { scope?: string; requestedId?: string; list?: Incident[]; detail?: IncidentDetail; error?: string } /* 사고 조회에서 사용할 IncidentData 타입을 정의한다 */

export function useIncidents(requestedId: string | undefined, scope: string, vpcId?: string) { /* 선택한 VPC의 사고 목록과 요청한 상세 기록을 함께 관리한다 */
  const [data, setData] = useState<IncidentData>({}) /* 데이터를 화면 상태로 두고 갱신 함수를 받는다 */
  const visible = usePageVisible() /* 사고 조회에서 표시 여부를 관리할 훅을 호출한다 */
  useEffect(() => { /* 사고 조회 상태와 외부 동작을 동기화한다 */
    if (!visible) return /* 표시 여부 조건이 성립하지 않는 경우를 처리한다 */
    const controller = new AbortController() /* 사고 조회 요청을 취소할 제어 객체를 만든다 */
    let timer: number | undefined /* let을 useIncidents 처리에 사용한다 */

    async function refresh() { /* 사고 조회에서 refresh 작업을 처리한다 */
      let list: Incident[] | undefined /* let을 refresh 처리에 사용한다 */
      try { /* 사고 조회 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const signal = () => AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)]) /* 사고 조회에서 사용할 신호 함수를 정의한다 */
        list = (await listIncidents(signal(), vpcId)).filter((row) => !vpcId || row.vpc_id === vpcId) /* 목록 조건에 맞는 항목만 남긴다 */
        const id = requestedId || list[0]?.id /* ID 값을 결정할 조건을 비교한다 */
        if (!controller.signal.aborted) setData((previous) => ({ scope, requestedId, list, /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          detail: previous.scope === scope && previous.detail?.incident.id === id ? previous.detail : undefined })) /* 상세 정보 항목에 대응하는 값을 지정한다 */
        const detail = id ? await getIncident(id, signal(), vpcId) : undefined /* 비동기 작업을 마친 뒤 상세 정보를 받는다 */
        if (vpcId && detail && detail.incident.vpc_id !== vpcId) throw new Error('선택한 VPC의 사고 기록을 확인할 수 없습니다.') /* 사고 조회의 VPC 식별자 조건을 검사한다 */
        if (!controller.signal.aborted) setData({ scope, requestedId, list, detail }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } catch (error) { /* 사고 조회에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!controller.signal.aborted) setData((previous) => ({ /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          scope, requestedId, list: list ?? (previous.scope === scope ? previous.list : undefined), /* 범위를 관련 항목에 포함한다 */
          detail: previous.scope === scope && previous.requestedId === requestedId ? previous.detail : undefined, /* 상세 정보 항목에 대응하는 값을 지정한다 */
          error: error instanceof Error ? error.message : '사고 기록을 조회하지 못했습니다.', /* 오류 값에 표시할 문구를 연결한다 */
        })) /* refresh의 처리 범위를 닫는다 */
      } /* refresh의 처리 범위를 닫는다 */
      if (!controller.signal.aborted) timer = window.setTimeout(refresh, 5_000) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    } /* refresh의 처리 범위를 닫는다 */

    void refresh() /* 사고 조회 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
    return () => { controller.abort(); window.clearTimeout(timer) } /* 기존 사고 조회 예약을 취소해 중복 실행을 막는다 */
  }, [visible, requestedId, scope, vpcId]) /* 사고 조회에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  if (data.scope !== scope) return {} /* data.scope 조건에 해당하면 여기서 결과를 반환한다 */
  return data.requestedId === requestedId ? data : { list: data.list } /* 사고 조회의 조건 충족 여부를 반환한다 */
} /* useIncidents의 처리 범위를 닫는다 */
