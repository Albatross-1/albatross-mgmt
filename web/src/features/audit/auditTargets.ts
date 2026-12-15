import type { ServiceObservation } from '../../observations/serviceHealth'
import type { AuditTarget, CceRepository, CceScope, ScanScope } from './auditApi'

export const repositoryScopes = { unix: 'linux', web: 'nginx', dbms: 'postgresql' } satisfies Record<CceRepository['id'], CceScope>

export function repositoryForScope(repositories: CceRepository[], scope: ScanScope) {
  const match = repositories.find(({ id }) => repositoryScopes[id] === (scope === 'auto' ? 'linux' : scope))
  return match ?? (scope === 'auto' ? repositories[0] : undefined)
}

export function auditTargetsForScope(targets: AuditTarget[], scope: ScanScope, roles: ReadonlyMap<string, string>,
  services: ReadonlyMap<string, ServiceObservation[]>) {
  if (scope === 'auto' || scope === 'linux') return targets
  return targets.filter(({ id, instance_id }) => {
    // AWS inventory uses the instance ID. A catalog's execution ID can be a separate alias.
    const role = roles.get(instance_id || id)
    if (role) return scope === 'nginx' ? role === 'web' : role === 'db' || role === 'db_standby'
    const service = scope === 'nginx' ? 'Nginx' : 'PostgreSQL'
    return (services.get(instance_id || id) ?? services.get(id))?.some(({ name, kind }) => kind === 'service' && name === service)
  })
}
