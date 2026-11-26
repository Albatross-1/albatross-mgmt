import { Bell, BellOff, Box, Check, ChevronDown, Cloud, Database, Globe, Layers, Network, Play, Server, ShieldCheck, Square, TriangleAlert } from 'lucide-react'
import { COLLECTION_MS, formatDateTime, formatTime, osForNode, RESTORE_STEPS, scopesForNode } from './demo'
import type { Alert, DemoEnvironment, DrillCollection, Report, ServerNode } from './demo'
import { loadDemoMetrics } from './demoData'
import { NodeMetrics, revealMetrics } from './NodeMetrics'
import { StatusMark } from './visuals'
import type { Tone } from './visuals'

type OverviewProps = {
  data: DemoEnvironment
  node?: ServerNode
  onNodeChange: (id: string) => void
  collection: DrillCollection
  requestedDown: ReadonlySet<string>
  onToggleNode: (id: string) => void
  restoreStep: number | null
  onRestoreDb: () => void
  latestReport: Report
  onViewReport: () => void
  onPrepareAudit: (id?: string) => void
}

function nodeState(node: ServerNode, down: ReadonlySet<string>, restored: boolean): { tone: Tone; label: string } {
  if (node.standby && !restored) return { tone: 'muted', label: '복구 대기' }
  if (down.has(node.id)) return { tone: 'bad', label: '장애 감지' }
  return { tone: 'good', label: '정상' }
}

function NodeCard({ node, selected, state, onSelect }: { node: ServerNode; selected: boolean; state: { tone: Tone; label: string }; onSelect: () => void }) {
  const Icon = { web: Globe, api: Layers, db: Database, management: Box, lab: Server }[node.layer]
  const name = node.name ?? node.id
  const services = node.standby && state.tone === 'muted' ? '' : node.serviceLabel ?? node.services.map((service) => service.name).join(' · ')
  const label = [name, services, state.label].filter(Boolean).join(' ')

  return (
    <button
      type="button"
      className={`node-card map-node ${selected ? 'selected' : ''}`}
      aria-pressed={selected}
      aria-label={label}
      aria-controls="node-inspector node-metrics"
      title={label}
      onClick={onSelect}
    >
      <span className={`node-icon node-${node.layer}`}><Icon size={17} aria-hidden="true" /></span>
      <span className="node-text"><strong className="mono">{name}</strong>{services && <small>{services}</small>}</span>
      <StatusMark tone={state.tone} />
    </button>
  )
}

function Topology({ data, selected, down, restored, onSelect }: {
  data: DemoEnvironment
  selected?: string
  down: ReadonlySet<string>
  restored: boolean
  onSelect: (id: string) => void
}) {
  const { cloud, local, vpn } = data
  const db = cloud.databaseRoute
  const database = data.nodes.find((node) => node.id === (restored ? db.restoreNodeId : db.primaryNodeId) && !down.has(node.id))
  const routes = cloud.ingress.routes.map((route) => {
    const candidates = data.nodes.filter((item) => item.layer === route.layer && cloud.zones.some((zone) => zone.id === item.location))
    const targets = candidates.filter((item) => !down.has(item.id))
    return { ...route, targets, degraded: targets.length < candidates.length }
  })
  const nodeCards = (location: string) => data.nodes.filter((item) => item.location === location).map((item) => (
    <NodeCard key={item.id} node={item} selected={item.id === selected} state={nodeState(item, down, restored)} onSelect={() => onSelect(item.id)} />
  ))

  return (
    <section className="card panel topology-panel" aria-labelledby="topology-title">
      <header className="panel-heading">
        <h2 id="topology-title">하이브리드 구성도</h2>
        <span className="clock"><span className="status-dot" />상태 {COLLECTION_MS / 1000}초 수집</span>
      </header>
      <div className="topology diagram-surface">
        <section className="cloud-block" aria-labelledby="aws-topology">
          <header className="environment-label">
            <h3 id="aws-topology"><Cloud size={18} aria-hidden="true" />{cloud.name}</h3>
            <span className="mono">VPC · {cloud.cidr}</span>
          </header>
          <div className="ingress-group">
            <details>
              <summary className="ingress">
                <span className="ingress-icon"><Network size={16} aria-hidden="true" /></span>
                <strong>{cloud.ingress.name}</strong><small className="mono">{cloud.ingress.protocol}</small><ChevronDown size={14} aria-hidden="true" />
              </summary>
              <ul className="ingress-routes mono" aria-label="로드밸런서 라우팅">
                {routes.map(({ path, service, targets }) => <li key={path}><code>{path}</code><span>{service} · {targets.map((item) => item.name ?? item.id).join(', ') || '정상 대상 없음'}</span></li>)}
              </ul>
            </details>
          </div>
          {routes.some((route) => route.degraded) && (
            <ul className="route-events" aria-label="로드밸런서 전환" aria-live="polite">
              {routes.filter((route) => route.degraded).map(({ path, service, targets }) => (
                <li key={path}><Network size={14} aria-hidden="true" /><span>{service} → {targets.map((item) => `${item.name ?? item.id} (AZ ${item.location})`).join(', ') || '정상 대상 없음'}</span></li>
              ))}
            </ul>
          )}
          <div className="branch-line" aria-hidden="true" />
          <div className="zone-grid">
            {cloud.zones.map((zone) => (
              <section className="zone" key={zone.id} aria-labelledby={`zone-${zone.id}`}>
                <header className="zone-label"><h4 id={`zone-${zone.id}`}>AZ {zone.id}</h4><span className="mono">{zone.name}</span></header>
                <div className="zone-nodes schematic-nodes">{nodeCards(zone.id)}</div>
              </section>
            ))}
          </div>
          <div className="db-route" role="status"><Database size={13} aria-hidden="true" /><span>{db.service} → <code>{db.endpoint}</code> → {database ? <strong className="mono">{database.name ?? database.id}</strong> : '연결 대기'}</span></div>
        </section>
        <div className="vpn-link" title={vpn.detail}><ShieldCheck size={14} aria-hidden="true" /><span>{vpn.name}</span></div>
        <section className="local-block" aria-labelledby="local-topology">
          <header className="environment-label"><h3 id="local-topology"><Box size={17} aria-hidden="true" />{local.name}</h3><span className="mono">{local.network}</span></header>
          <div className="local-nodes">{nodeCards(local.id)}</div>
        </section>
      </div>
      <ul className="map-legend" aria-label="노드 상태 범례">
        <li><StatusMark tone="good" />정상</li>
        <li><StatusMark tone="bad" />장애</li>
        <li><StatusMark tone="muted" />복구 대기</li>
      </ul>
    </section>
  )
}

function NodeDetails({ node, data, collection, requestedDown, onToggleNode, onPrepareAudit, restoreStep, onRestoreDb }: Omit<OverviewProps, 'node' | 'onNodeChange' | 'latestReport' | 'onViewReport'> & { node: ServerNode }) {
  const { local, cloud: { databaseRoute: db } } = data
  const requestedStop = requestedDown.has(node.id)
  const pending = collection.downNodes.has(node.id) !== requestedStop
  const restored = restoreStep === RESTORE_STEPS.length
  const state = nodeState(node, collection.downNodes, restored)
  const scopes = scopesForNode(node)
  const awaitingRestore = collection.downNodes.has(db.primaryNodeId) && [db.primaryNodeId, db.restoreNodeId].includes(node.id)
  const drillLocked = node.id === db.primaryNodeId && restoreStep !== null
  const subject = node.services.length === 1 ? node.services[0].name : '노드'

  return (
    <section id="node-inspector" className="card panel details-panel" aria-label="선택한 노드 상태">
      <header className="panel-heading">
        <h2><span className="mono">{node.name ?? node.id}</span><small className="subtle">{node.location === local.id ? local.id : `AZ ${node.location}`} · {node.network}</small></h2>
        <span className={`badge tag ${state.tone}`}><StatusMark tone={state.tone} />{state.label}</span>
      </header>
      <div className="details-content">
        {(!node.standby || restored) && <details className="detail-disclosure">
          <summary>서비스·점검 범위 <ChevronDown size={16} aria-hidden="true" /></summary>
          <div className="service-list">
            <p className="subtle">{osForNode(node)}</p>
            <ul>{node.services.map((service) => <li key={service.name}><strong>{service.name}</strong><small>{service.evidence}</small></li>)}</ul>
            {scopes.length > 0 && <div className="tag-list" aria-label="자동 선택된 점검 범위">{scopes.map((scope) => <span className="badge tag muted" key={scope.label}>{scope.label}</span>)}</div>}
          </div>
        </details>}
        {(node.drill || node.scan) && (
          <div className="node-actions">
            {node.drill && <button type="button" className="btn btn-outline ops-button" disabled={pending || drillLocked} onClick={() => onToggleNode(node.id)}>
              {requestedStop ? <Play size={14} aria-hidden="true" /> : <Square size={14} aria-hidden="true" />}
              {subject} {requestedStop ? '시작' : '중지'} 시연
            </button>}
            {node.scan && <button type="button" className="btn btn-outline ops-button" onClick={() => onPrepareAudit(node.id)}><ShieldCheck size={16} aria-hidden="true" />이 노드 점검</button>}
          </div>
        )}
        {pending && <p className="subtle" role="status">다음 수집 대기</p>}
        {awaitingRestore && (
          <div className="db-recovery">
            {restoreStep === null ? (
              <button type="button" className="btn btn-outline ops-button" disabled={!requestedDown.has(db.primaryNodeId)} onClick={onRestoreDb}><Database size={15} aria-hidden="true" />백업 복구 시연</button>
            ) : (
              <ol aria-label="DB 복구 진행" aria-live="polite">
                {RESTORE_STEPS.map((step, index) => (
                  <li key={step} aria-current={index === restoreStep ? 'step' : undefined}>
                    <StatusMark tone={index < restoreStep ? 'good' : index === restoreStep ? 'blue' : 'muted'} />
                    {step}<span className="visually-hidden">{index < restoreStep ? ' 완료' : index === restoreStep ? ' 진행 중' : ' 대기'}</span>
                  </li>
                ))}
              </ol>
            )}
          </div>
        )}
      </div>
    </section>
  )
}

function Alerts({ alerts, nodes }: { alerts: Alert[]; nodes: ServerNode[] }) {
  return (
    <section className="card panel alerts-panel" aria-labelledby="alerts-title">
      <header className="panel-heading"><h2 id="alerts-title"><Bell size={16} aria-hidden="true" />Grafana 알림</h2><span className="subtle mono">{alerts.length}건</span></header>
      <div aria-live="polite" aria-relevant="additions text">
        {alerts.length === 0 ? <p className="empty-inline alert-empty"><BellOff size={16} aria-hidden="true" />알림 없음</p> : (
          <ul className="alert-list">
            {alerts.map(({ at, nodeId, running }) => {
              const node = nodes.find(({ id }) => id === nodeId)
              return <li key={`${nodeId}:${at}`}>
                <span className={`alert-icon ${running ? 'good' : 'bad'}`}>{running ? <Check size={17} aria-hidden="true" /> : <TriangleAlert size={17} aria-hidden="true" />}</span>
                <div><strong>{node?.name ?? nodeId} {running ? '복구' : '장애 감지'}</strong><small className="mono">{node?.services.map((service) => service.name).join(' · ')}</small></div>
                <time className="mono" dateTime={new Date(at).toISOString()}>{formatTime(at)} KST</time>
              </li>
            })}
          </ul>
        )}
      </div>
    </section>
  )
}

export function Overview(props: OverviewProps) {
  const { data, node, collection } = props
  const failures = props.latestReport.findings.filter(({ passed }) => !passed).length
  const restored = props.restoreStep === RESTORE_STEPS.length
  const states = data.nodes.map((item) => nodeState(item, collection.downNodes, restored))
  const active = states.filter((state) => state.tone === 'good').length
  const standby = states.filter((state) => state.tone === 'muted').length
  const localCount = data.nodes.filter((item) => item.location === data.local.id).length

  return (
    <div className="page overview-page">
      <header className="page-heading">
        <h1 tabIndex={-1}>운영 현황</h1>
        <button className="btn btn-solid ops-button" type="button" onClick={() => props.onPrepareAudit()}><ShieldCheck size={16} aria-hidden="true" />새 CCE 점검</button>
      </header>
      <div className="summary-strip row g-0">
        <section className="stat col">
          <h2>관리 노드</h2><div className="stat-value">{data.nodes.length}<span>대</span></div><p>AWS {data.nodes.length - localCount} · {data.local.id} {localCount}</p>
        </section>
        <section className="stat col">
          <h2>정상 노드</h2><div className="stat-value">{active}<span>대</span></div><p>대기 {standby} · 장애 {states.length - active - standby}</p>
        </section>
        <button className="stat stat-link col" type="button" title={formatDateTime(props.latestReport.createdAt)} onClick={props.onViewReport}>
          <span className="stat-label">점검 미충족</span><span className="stat-value">{failures}<span>건</span></span><span className="stat-caption mono">{props.latestReport.id}</span>
        </button>
      </div>
      <div className="overview-workbench">
        <div className="workbench-map panel-stack">
          <Topology data={data} selected={node?.id} down={collection.downNodes} restored={restored} onSelect={(id) => { props.onNodeChange(id); revealMetrics() }} />
          {node && <NodeDetails {...props} node={node} />}
        </div>
        <div className="panel-stack">
          {node && <NodeMetrics nodeId={node.id} nodeName={node.name ?? node.id} load={loadDemoMetrics} />}
          <Alerts alerts={collection.alerts} nodes={data.nodes} />
        </div>
      </div>
    </div>
  )
}
