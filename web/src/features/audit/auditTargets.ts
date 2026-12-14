import type { ServiceObservation } from '../../observations/serviceHealth'
import type { AuditTarget, ScanScope } from './auditApi'

export function auditTargetsForScope(targets: AuditTarget[], scope: ScanScope, roles: ReadonlyMap<string, string>,
  services: ReadonlyMap<string, ServiceObservation[]>) {
  if (scope === 'auto' || scope === 'linux') return targets
  return targets.filter(({ id }) => {
    const role = roles.get(id)
    if (role) return scope === 'nginx' ? role === 'web' : role === 'db' || role === 'db_standby'
    const service = scope === 'nginx' ? 'Nginx' : 'PostgreSQL'
    return services.get(id)?.some(({ name, kind }) => kind === 'service' && name === service)
  })
}
