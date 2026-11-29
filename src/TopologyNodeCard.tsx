import { Network } from 'lucide-react'
import { ResourceMark, WorkloadMark } from './visuals'
import type { ResourceStatus } from './visuals'

export function TopologyNodeCard({ id, name, compute, workloads, status, privateIp, albTarget, selected, onSelect }: {
  id: string; name: string; compute: 'EC2' | 'VMware'; workloads: readonly string[]; status: ResourceStatus
  privateIp?: string | null; albTarget: boolean; selected: boolean; onSelect: () => void
}) {
  const title = workloads.join(' · ') || compute

  return <button type="button" id={'topology-node:' + id} className="flow-node" aria-controls="resource-inspector"
    aria-pressed={selected} onClick={onSelect}
    aria-label={[title, name, privateIp ? '사설 IP ' + privateIp : undefined, albTarget ? 'ALB 등록 대상' : undefined, status.label]
      .filter(Boolean).join(' · ')}>
    <span className="flow-node-identity"><WorkloadMark names={workloads} /><strong>{title}</strong></span>
    <ResourceMark status={status} />
    <span className="flow-node-meta">
      {workloads.length > 0 && <span className="flow-compute-label">{compute}</span>}<small>{name}</small>
      {albTarget && <span className="flow-node-alb" title="ALB 등록 대상"><Network size={12} aria-hidden="true" />ALB</span>}
    </span>
    {privateIp && <small className="flow-node-address">사설 IP <code>{privateIp}</code></small>}
  </button>
}
