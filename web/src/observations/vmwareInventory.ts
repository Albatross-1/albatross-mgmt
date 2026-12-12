import { startPolling } from './polling'
import { requestJson } from '../api/client.ts'
import { useEffect, useState } from 'react'
import type { AwsInstance } from './awsInventory'

type VmwareNode = { id: string; name: string; address: string }
type VmwareState = { nodes: AwsInstance[]; error?: string }

export function useVmwareInventory(active: boolean): VmwareState {
  const [state, setState] = useState<VmwareState>({ nodes: [] })

  useEffect(() => {
    if (!active) return
    return startPolling(async (signal) => {
      try {
        const result = await requestJson<{ source: string; nodes: VmwareNode[] }>(
          '/api/inventory/vmware', 'VMware 인벤토리를 조회하지 못했습니다.', { signal })
        if (result?.source !== 'vmware' || !Array.isArray(result.nodes)) throw new Error('VMware 인벤토리 응답을 확인하세요.')
        const nodes: AwsInstance[] = result.nodes.map(({ id, name, address }: VmwareNode) => ({
          id, name, private_ip: address, state: 'registered', instance_type: 'VMware',
          subnet_id: null, availability_zone: null,
        }))
        if (!signal.aborted) setState({ nodes })
      } catch (error) {
        if (!signal.aborted) setState({ nodes: [], error: error instanceof Error ? error.message : 'VMware 인벤토리를 조회하지 못했습니다.' })
      }
      return 10_000
    }).stop
  }, [active])

  return state
}
