import { Activity, Check, Clock3, Minus, Network, Server, TriangleAlert } from 'lucide-react'
import { formatTime } from './time'
import { WorkloadMark } from './visuals'
import type { NodeStatuses } from './monitoringStatus'
import type { NodeRequestActivity } from './observations/requestActivity'

type Compute = 'EC2' | 'VMware'
const computeIcons = { good: Check, bad: TriangleAlert, blue: Clock3, muted: Minus }

export function NodeStatusList({ compute, statuses, requests }: {
  compute: Compute; statuses: NodeStatuses; requests?: NodeRequestActivity
}) {
  const ComputeIcon = computeIcons[statuses.compute.tone]
  return <span className="node-status-list">
    <span className="node-status-line" data-tone={statuses.compute.tone} title={compute === 'EC2' ? statuses.compute.label : undefined}>
      <Server size={16} strokeWidth={2} aria-hidden="true" /><strong>{compute} 상태</strong>
      {compute === 'EC2'
        ? <span className="node-compute-status" role="img" aria-label={statuses.compute.label}><ComputeIcon size={16} strokeWidth={2} aria-hidden="true" /></span>
        : <span className="node-status-value">{statuses.compute.label}</span>}
    </span>
    {statuses.service && <span className="node-status-line" data-tone={statuses.service.tone}>
      <Activity size={16} strokeWidth={2} aria-hidden="true" /><strong>서비스 상태</strong><span className="node-status-value">{statuses.service.label}</span>
    </span>}
    {statuses.observed && <span className="node-status-line" data-tone="blue">
      <span>시연 · {statuses.observed.label}</span>
      <time className="node-status-value" dateTime={statuses.observed.at}>{formatTime(Date.parse(statuses.observed.at))}</time>
    </span>}
    {requests && <span key={requests.recentRequest ?? 'requests'} className="node-status-line node-request-activity"
      title={requests.description} data-recent={Boolean(requests.recentRequest)}>
      <span>{requests.label}</span><span className="node-status-value">{requests.value}</span>
    </span>}
  </span>
}

export function TopologyNodeCard({ id, name, compute, workloads, statuses, privateIp, albTarget, selected, onSelect, requests }: {
  id: string; name: string; compute: Compute; workloads: readonly string[]; statuses: NodeStatuses
  privateIp?: string | null; albTarget: boolean; selected: boolean; onSelect: () => void; requests?: NodeRequestActivity
}) {
  const title = workloads.join(' · ') || compute

  return <button type="button" id={'topology-node:' + id} className="flow-node" aria-controls="resource-inspector"
    aria-pressed={selected} onClick={onSelect}
    aria-label={[title, name, privateIp ? '사설 IP ' + privateIp : undefined, albTarget ? 'ALB 등록 대상' : undefined,
      compute + ' 상태 ' + statuses.compute.label, statuses.service && '서비스 상태 ' + statuses.service.label,
      statuses.observed && '시연 ' + statuses.observed.label + ' ' + formatTime(Date.parse(statuses.observed.at)), requests?.description]
      .filter(Boolean).join(' · ')}>
    <span className="flow-node-identity"><WorkloadMark names={workloads} /><strong>{title}</strong></span>
    <span className="flow-node-meta">
      {workloads.length > 0 && <span className="flow-compute-label">{compute}</span>}<small>{name}</small>
      {albTarget && <span className="flow-node-alb" title="ALB 등록 대상"><Network size={12} aria-hidden="true" />ALB</span>}
    </span>
    {privateIp && <small className="flow-node-address">사설 IP <code>{privateIp}</code></small>}
    <NodeStatusList compute={compute} statuses={statuses} requests={requests} />
  </button>
}
