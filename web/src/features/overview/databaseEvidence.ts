import type { AwsInstance } from '../../observations/awsInventory'
import type { RecoveryStatus } from '../incidents/recoveryStatus'
import type { TrafficSnapshot } from '../../observations/trafficData'

type Connection = { app: AwsInstance; database: AwsInstance; at: string; state: 'connected' }
type Check = Connection | { app: AwsInstance; at: string; state: 'unavailable' | 'unidentified' }

export type DatabaseEvidence = { checks: Check[]; connections: Connection[] }

export function databaseEvidence(snapshot: TrafficSnapshot | undefined, instances: readonly AwsInstance[], recovery: RecoveryStatus | null | undefined): DatabaseEvidence {
  const checks: Check[] = []
  if (!snapshot) return { checks, connections: [] }

  const byId = new Map(instances.map((node) => [node.id, node]))
  const since = recovery ? Date.parse(recovery.updated_at) : -Infinity
  for (const probe of snapshot.probes) {
    const app = probe.node_id ? byId.get(probe.node_id) : undefined
    if (app?.role !== 'api' || probe.outcome !== 'observed' || !probe.database_state) continue

    const at = probe.started_at ?? (recovery ? '' : snapshot.collected_at)
    if (!(Date.parse(at) >= since)) continue

    const database = probe.database_node_id ? byId.get(probe.database_node_id) : undefined
    if (probe.database_state === 'connected' && probe.status_code === 200 && (database?.role === 'db' || database?.role === 'db_restore')) {
      checks.push({ app, database, at, state: 'connected' })
    } else {
      checks.push({ app, at, state: probe.database_state === 'unavailable' ? 'unavailable' : 'unidentified' })
    }
  }

  const connections = checks.filter((check): check is Connection => check.state === 'connected'
    && (check.database.role !== 'db_restore'
      || (check.database.id === recovery?.target_id && (recovery.phase === 'dns_active' || recovery.phase === 'dns_observed'))))
  return { checks, connections }
}
