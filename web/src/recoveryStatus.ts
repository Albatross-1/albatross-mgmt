import { scopedApi } from './stackScope'
import { useEffect, useState } from 'react'
import { healthPollInterval } from './observations/serviceHealth'

const phases = ['restoring', 'switching_dns', 'dns_active', 'dns_observed', 'restore_failed', 'dns_failed'] as const
const watchPhases = ['waiting', 'fenced', 'completed', 'failed'] as const
export type RecoveryPhase = typeof phases[number]

export type RecoveryStatus = {
  vpc_id: string
  primary_id: string
  target_id: string
  backup_id: string
  incident_id?: string | null
  backup_created_at?: string | null
  endpoint: string
  phase: RecoveryPhase
  change_id?: string | null
  updated_at: string
}

export type RecoveryWatch = {
  vpc_id: string
  primary_id: string
  target_id: string
  phase: typeof watchPhases[number]
  updated_at: string
}

type RecoveryState = {
  vpcId?: string
  status?: RecoveryStatus | null
  watch?: RecoveryWatch | null
  error?: string
  watchError?: string
}

export function useRecoveryStatus(vpcId?: string): RecoveryState {
  const [state, setState] = useState<RecoveryState>({})

  useEffect(() => {
    setState({})
    if (!vpcId) return
    const controller = new AbortController()
    let timer: number | undefined

    async function recoveryStatus() {
      const response = await fetch(scopedApi('/api/database/recovery?' + new URLSearchParams({ vpc_id: vpcId! })), { signal: controller.signal, cache: 'no-store' })
      if (!response.ok) throw new Error('DB 복구 기록을 조회하지 못했습니다.')
      const status: RecoveryStatus | null = await response.json()
      if (status && (!phases.includes(status.phase) || typeof status.backup_id !== 'string' || !Number.isFinite(Date.parse(status.updated_at)))) {
        throw new Error('DB 복구 기록 형식을 확인하세요.')
      }
      return status?.vpc_id === vpcId ? status : null
    }

    async function recoveryWatch() {
      const response = await fetch(scopedApi('/api/database/recovery-watch?' + new URLSearchParams({ vpc_id: vpcId! })), { signal: controller.signal, cache: 'no-store' })
      if (response.status === 404) return undefined
      if (!response.ok) throw new Error('DB 복구 감시 상태를 조회하지 못했습니다.')
      const watch: RecoveryWatch | null = await response.json()
      if (watch && (!watchPhases.includes(watch.phase) || !Number.isFinite(Date.parse(watch.updated_at)))) {
        throw new Error('DB 복구 감시 기록 형식을 확인하세요.')
      }
      return watch?.vpc_id === vpcId ? watch : null
    }

    async function load() {
      const [recovery, observer] = await Promise.allSettled([recoveryStatus(), recoveryWatch()])
      if (controller.signal.aborted) return
      setState((previous) => {
        const last = previous.vpcId === vpcId ? previous : undefined
        return {
          vpcId,
          status: recovery.status === 'fulfilled' ? recovery.value : last?.status,
          watch: observer.status === 'fulfilled' ? observer.value : last?.watch,
          error: recovery.status === 'rejected' ? recovery.reason.message : undefined,
          watchError: observer.status === 'rejected' ? observer.reason.message : undefined,
        }
      })
      if (!controller.signal.aborted) timer = window.setTimeout(load, healthPollInterval)
    }

    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [vpcId])

  return state.vpcId === vpcId ? state : {}
}
