import { useEffect, useMemo, useState } from 'react'

export type DatabaseBackup = {
  stack_id: string
  vpc_id: string | null
  status: 'verified' | 'no_backup' | 'not_configured' | 'unavailable'
  destination: { bucket_name: string; region: string; configured_source_instance_id: string } | null
  latest_backup: {
    backup_id: string; source_instance_id: string; created_at: string | null; observed_at: string; evidence: 's3_manifest'
  } | null
  schedule?: { status: 'active' | 'inactive'; on_calendar: string | null; enabled: boolean; next_run_at: string | null; observed_at: string } | null
}

export function backupScheduleLabel(schedule: DatabaseBackup['schedule']) {
  if (!schedule) return '주기 미확인'
  if (schedule.status === 'inactive' || !schedule.enabled) return '자동 실행 꺼짐'
  const rule = schedule.on_calendar
  const seoulDaily = rule?.match(/^\*-\*-\* (\d{2}:\d{2}):00 Asia\/Seoul$/)
  return seoulDaily ? `매일 ${seoulDaily[1]} KST` : rule ?? '주기 미확인'
}

export function useDatabaseBackup(stackId?: string, vpcId?: string, completedDestroy?: string) {
  const scope = useMemo(() => stackId && vpcId ? { stackId, vpcId, completedDestroy } : undefined,
    [stackId, vpcId, completedDestroy])
  const [snapshot, setSnapshot] = useState<{ scope: NonNullable<typeof scope>; data: DatabaseBackup }>()
  useEffect(() => {
    if (!scope) return
    const requestScope = scope
    const { stackId, vpcId } = requestScope
    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      try {
        const response = await fetch('/api/stacks/' + encodeURIComponent(stackId) + '/database-backup', {
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20_000)]), cache: 'no-store',
        })
        const data: DatabaseBackup | undefined = response.ok ? await response.json() : undefined
        if (!controller.signal.aborted) {
          setSnapshot(data?.stack_id === stackId && data.vpc_id === vpcId ? { scope: requestScope, data } : undefined)
        }
      } catch {
        if (!controller.signal.aborted) setSnapshot(undefined)
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, 60_000)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [scope])
  return snapshot?.scope === scope ? snapshot?.data : undefined
}
