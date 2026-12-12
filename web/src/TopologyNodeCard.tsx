import { Activity, Check, CircleX, Clock3, Crown, Minus, Network, Server } from 'lucide-react'
import { formatTime } from './time'
import { WorkloadMark } from './visuals'
import type { NodeStatus, NodeStatuses } from './monitoringStatus'
import type { NodeRequestActivity } from './observations/requestActivity'

type Compute = 'EC2' | 'VMware'
const stateIcons = { good: Check, bad: CircleX, warning: Clock3, blue: Clock3, muted: Minus }

function StateIcon({ status }: { status: NodeStatus }) {
  const Icon = status.icon ?? stateIcons[status.tone]
  return <span className="node-state-icon" role="img" aria-label={status.label} title={status.label}>
    <Icon size={16} strokeWidth={2.25} aria-hidden="true" />
  </span>
}

export function NodeStatusList({ compute, statuses, requests, detail = false }: {
  compute: Compute; statuses: NodeStatuses; requests?: NodeRequestActivity; detail?: boolean
}) {
  return <span className="node-status-list">
    <span className="node-status-line" data-tone={statuses.compute.tone} title={statuses.compute.label}>
      <Server size={16} strokeWidth={2} aria-hidden="true" /><strong>{compute} 상태</strong>
      <StateIcon status={statuses.compute} />
      {detail && statuses.compute.tone !== 'good' && <span aria-hidden="true" className="node-status-value">{statuses.compute.label}</span>}
      {statuses.primary && <span className="node-leader" title="DB Writer가 확인한 현재 Primary">
        <Crown size={13} aria-hidden="true" />리더
      </span>}
    </span>
    {statuses.service && <span key={requests?.recentRequest ?? 'service'} className="node-status-line node-service-state"
      data-tone={statuses.service.tone} data-recent={Boolean(requests?.recentRequest)} title={statuses.service.label}>
      <Activity size={16} strokeWidth={2} aria-hidden="true" /><strong>서비스 상태</strong>
      <StateIcon status={statuses.service} />
      {detail && statuses.service.tone !== 'good' && <span aria-hidden="true" className="node-status-value">{statuses.service.label}</span>}
    </span>}
    {statuses.observed && <span className="node-status-line" data-tone="blue">
      <span>{statuses.observed.label}</span>
      <time className="node-status-value" dateTime={statuses.observed.at}>{formatTime(Date.parse(statuses.observed.at))}</time>
    </span>}
    {detail && requests && <span className="node-status-line node-request-activity">{requests.description}</span>}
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
      statuses.primary && 'DB 리더', statuses.observed && statuses.observed.label + ' ' + formatTime(Date.parse(statuses.observed.at)), requests?.description]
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
