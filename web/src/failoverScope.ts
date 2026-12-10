export type Workload = 'web' | 'api' | 'db'

export type FailoverScope = {
  vpc_id: string
  node_id: string
  workload: Workload
}

export function sameFailoverScope(checked: FailoverScope | null | undefined, selected: FailoverScope) {
  return checked?.vpc_id === selected.vpc_id && checked.node_id === selected.node_id
    && checked.workload === selected.workload
}
