import { usePageVisible } from '../../../observations/visibility'
import { useEffect, useState } from 'react'
import { getIncident, listIncidents } from '../incidentData'
import type { Incident, IncidentDetail } from '../incidentData'

type IncidentData = { scope?: string; requestedId?: string; list?: Incident[]; detail?: IncidentDetail; error?: string }

export function useIncidents(requestedId: string | undefined, scope: string, vpcId?: string) {
  const [data, setData] = useState<IncidentData>({})
  const visible = usePageVisible()
  useEffect(() => {
    if (!visible) return
    const controller = new AbortController()
    let timer: number | undefined

    async function refresh() {
      let list: Incident[] | undefined
      try {
        const signal = () => AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)])
        list = (await listIncidents(signal(), vpcId)).filter((row) => !vpcId || row.vpc_id === vpcId)
        const id = requestedId || list[0]?.id
        if (!controller.signal.aborted) setData((previous) => ({ scope, requestedId, list,
          detail: previous.scope === scope && previous.detail?.incident.id === id ? previous.detail : undefined }))
        const detail = id ? await getIncident(id, signal(), vpcId) : undefined
        if (vpcId && detail && detail.incident.vpc_id !== vpcId) throw new Error('선택한 VPC의 사고 기록을 확인할 수 없습니다.')
        if (!controller.signal.aborted) setData({ scope, requestedId, list, detail })
      } catch (error) {
        if (!controller.signal.aborted) setData((previous) => ({
          scope, requestedId, list: list ?? (previous.scope === scope ? previous.list : undefined),
          detail: previous.scope === scope && previous.requestedId === requestedId ? previous.detail : undefined,
          error: error instanceof Error ? error.message : '사고 기록을 조회하지 못했습니다.',
        }))
      }
      if (!controller.signal.aborted) timer = window.setTimeout(refresh, 5_000)
    }

    void refresh()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [visible, requestedId, scope, vpcId])
  if (data.scope !== scope) return {}
  return data.requestedId === requestedId ? data : { list: data.list }
}
