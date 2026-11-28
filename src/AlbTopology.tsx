import { ArrowRight, Database, Network } from 'lucide-react'
import { albHealthState } from './availabilityTimeline'
import type { AwsInstance } from './awsInventory'
import { formatTime } from './time'
import type { AlbTarget, TrafficState } from './trafficData'
import { StatusMark } from './visuals'
import type { Tone } from './visuals'

const targetLabels: Record<string, { label: string; tone: Tone }> = {
  initial: { label: '검사 중', tone: 'blue' },
  draining: { label: '연결 종료 중', tone: 'blue' },
  unused: { label: '미사용', tone: 'muted' },
  unavailable: { label: '미확인', tone: 'muted' },
}

export function albStatus(target: AlbTarget): { label: string; tone: Tone } {
  const { state } = target
  const verdict = albHealthState(target)
  if (verdict === 'healthy') return { label: '정상', tone: 'good' }
  if (verdict === 'unhealthy') return { label: state === 'unused' ? 'EC2 요청 불가' : '장애', tone: 'bad' }
  return targetLabels[state] ?? { label: state, tone: 'muted' }
}

export function AlbTopology({ traffic, instances, onSelect }: {
  traffic: TrafficState
  instances: AwsInstance[]
  onSelect: (id: string) => void
}) {
  const { snapshot, error } = traffic
  if (error) return <p className="live-empty live-edge-message" role="status">{error}</p>
  if (!snapshot?.edges.length) return null
  const byId = new Map(instances.map((node) => [node.id, node]))
  const health = new Map(snapshot.health.map((group) => [group.group_arn, group.targets]))

  return (
    <section className="live-edge-panel" aria-label="ALB 경로와 대상">
      {snapshot.edges.map((edge) => {
        const probes = snapshot.probes.filter(({ edge_arn }) => edge_arn === edge.arn)
        const names = new Map(edge.groups.map((group) => [group.arn, group.name]))
        return (
          <div key={edge.arn} className="live-edge">
            <header><Network size={18} aria-hidden="true" /><strong>{edge.name}</strong>
              <span className="subtle mono">{edge.listeners.map(({ protocol, port }) => `${protocol} ${port}`).join(' · ')}</span>
            </header>
            {probes.length > 0 && (
              <ul className="edge-probes" aria-label="ALB 요청 응답">
                {probes.map((probe) => {
                  const node = probe.node_id ? byId.get(probe.node_id) : undefined
                  const database = probe.database_node_id ? byId.get(probe.database_node_id) : undefined
                  const started = Date.parse(probe.started_at ?? '')
                  return (
                    <li key={probe.path}>
                      <code title={probe.path}>{probe.path}</code>
                      <ArrowRight size={14} aria-hidden="true" />
                      {node ? (
                        <button type="button" className="edge-node-link" onClick={() => onSelect(node.id)}>
                          {node.name ?? node.id}<small>{node.availability_zone} · HTTP {probe.status_code}</small>
                        </button>
                      ) : <span>{probe.status_code ? `HTTP ${probe.status_code} · 처리 서버 미확인` : '응답 없음'}</span>}
                      {probe.database_state && (
                        <div className="edge-database" role="status" aria-label="PostgreSQL 연결">
                          <Database size={14} aria-hidden="true" />
                          <strong>PostgreSQL</strong>
                          {database ? (
                            <>
                              <button type="button" className="edge-node-link" onClick={() => onSelect(database.id)}>{database.name ?? database.id}</button>
                              <span className="badge tag good"><StatusMark tone="good" />연결 확인</span>
                              <small className="subtle mono">{database.availability_zone}</small>
                            </>
                          ) : probe.database_state === 'unavailable' ? (
                            <span className="badge tag bad"><StatusMark tone="bad" />연결 실패</span>
                          ) : <span className="subtle">DB 노드 미확인</span>}
                          {probe.started_at && Number.isFinite(started) && (
                            <time className="subtle mono" dateTime={probe.started_at} title="DB 조회 요청 시각 (KST)">{formatTime(started)} KST</time>
                          )}
                        </div>
                      )}
                    </li>
                  )
                })}
              </ul>
            )}
            <details>
              <summary>리스너 규칙과 대상 상태</summary>
              <ul className="edge-routes">
                {edge.listeners.flatMap((listener) => listener.routes.filter((rule) => rule.forward.length > 0).map((rule) => (
                  <li key={rule.id}>
                    <code>{rule.priority != null && <span className="subtle">#{rule.priority} · </span>}
                      {rule.default ? '기본 경로' : [...rule.hosts, ...rule.paths, ...rule.other_conditions].join(' · ')}</code>
                    <ArrowRight size={12} aria-hidden="true" />
                    <span>{rule.forward.map((item) => `${names.get(item.group_arn) ?? item.group_arn}${item.weight === null ? '' : ` (${item.weight})`}`).join(' · ')}</span>
                  </li>
                )))}
              </ul>
              {edge.groups.map((group) => (
                <div className="edge-group" key={group.arn}>
                  <strong>{group.name}</strong>
                  <ul aria-label={group.name}>
                    {(health.get(group.arn) ?? []).map((target) => {
                      const node = target.node_id ? byId.get(target.node_id) : undefined
                      const status = albStatus(target)
                      return (
                        <li key={`${target.id}:${target.port ?? ''}`}>
                          <span>{node?.name ?? target.id}<small className="mono">{target.zone}</small></span>
                          <span className={`badge tag ${status.tone}`} title={target.reason ?? undefined}><StatusMark tone={status.tone} />{status.label}</span>
                        </li>
                      )
                    })}
                  </ul>
                  {!health.get(group.arn)?.length && <small className="subtle">등록된 대상 없음</small>}
                </div>
              ))}
            </details>
          </div>
        )
      })}
      {snapshot.probe_error && <p className="live-empty" role="status">{snapshot.probe_error}</p>}
    </section>
  )
}
