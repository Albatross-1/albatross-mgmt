import { useEffect, useState } from 'react'
import type { AwsInstance } from './observations/awsInventory'

type VmwareNode = { id: string; name: string; address: string }
type VmwareState = { nodes: AwsInstance[]; error?: string }

export function useVmwareInventory(): VmwareState {
  const [state, setState] = useState<VmwareState>({ nodes: [] })

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      try {
        const response = await fetch('/api/inventory/vmware', { signal: controller.signal, cache: 'no-store' })
        const result = await response.json().catch(() => null)
        if (!response.ok) throw new Error(typeof result?.detail === 'string' ? result.detail : 'VMware 인벤토리를 조회하지 못했습니다.')
        if (result?.source !== 'vmware' || !Array.isArray(result.nodes)) throw new Error('VMware 인벤토리 응답을 확인하세요.')
        const nodes: AwsInstance[] = result.nodes.map(({ id, name, address }: VmwareNode) => ({
          id, name, private_ip: address, state: 'registered', instance_type: 'VMware',
          subnet_id: null, availability_zone: null,
        }))
        if (!controller.signal.aborted) setState({ nodes })
      } catch (error) {
        if (!controller.signal.aborted) setState({ nodes: [], error: error instanceof Error ? error.message : 'VMware 인벤토리를 조회하지 못했습니다.' })
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, 10_000)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [])

  return state
}
