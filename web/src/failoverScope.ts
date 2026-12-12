export type Workload = 'web' | 'api' | 'db'

export type FailoverScope = {
  vpc_id: string
  node_id: string
  workload: Workload
}

export type DemoAction = 'service' | 'ec2'

export function canStartDemo(scope: FailoverScope, action: DemoAction, candidate?: {
  target: { id: string } | null
  standby?: { id: string } | null
  service_enabled: boolean
  ec2_enabled: boolean
}) {
  if (candidate?.target?.id !== scope.node_id) return false
  if (scope.workload === 'db' && (!candidate.standby?.id || candidate.standby.id === scope.node_id)) return false
  return action === 'service' ? candidate.service_enabled === true : candidate.ec2_enabled === true
}

export function sameFailoverScope(checked: FailoverScope | null | undefined, selected: FailoverScope) {
  return checked?.vpc_id === selected.vpc_id && checked.node_id === selected.node_id
    && checked.workload === selected.workload
}
