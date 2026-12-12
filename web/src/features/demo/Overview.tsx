import { useEffect, useState } from 'react'
import { Activity, ArrowUpRight, Bell, BellOff, Check, ChevronDown, Database, Play, ServerOff, ShieldCheck, Square, TriangleAlert } from 'lucide-react'
import { formatDateTime, formatTime, osForNode, RESTORE_STEPS, scopesForNode } from './demo'
import { AuditScopeTags } from '../audit/AuditCheckPlan'
import type { ScanScope } from '../audit/auditApi'
import type { Alert, DemoEnvironment, DrillCollection, Report, ServerNode } from './demo'
import { loadDemoMetrics } from './demoData'
import { incidentHref } from '../incidents/incidentData'
import { ArchitectureMap, NetworkInspector } from '../overview/ArchitectureMap'
import { computeStatus } from '../monitoring/monitoringStatus'
import type { ResourceSelection } from '../overview/ArchitectureMap'
import { OverviewWorkbench } from '../overview/OverviewWorkbench'
import { ServerMetrics } from '../monitoring/ServerMetrics'
import { demoStageCount, TerraformProgress } from '../terraform/TerraformProgress'
import { demoArchitecture } from './demoArchitecture'
import { StackSelector } from '../stacks/StackSelector'
import { FleetStatusBar, ResourceMark, StatusMark, WorkloadMark } from '../../components/visuals'
import type { Tone } from '../../components/visuals'
import { serviceNames } from '../overview/workloadIdentity'

type OverviewProps = {
  data: DemoEnvironment
  collection: DrillCollection
  requestedDown: ReadonlySet<string>
  onToggleNode: (id: string, kind?: 'service' | 'server') => void
  faultKinds: ReadonlyMap<string, 'service' | 'server'>
  restoreStep: number | null
  onRestoreDb: () => void
  latestReport: Report
  onViewReport: () => void
  onPrepareAudit: (id?: string, scope?: ScanScope) => void
}

function nodeState(node: ServerNode, down: ReadonlySet<string>, restored: boolean): { tone: Tone; label: string } {
  if (node.standby && !restored) return { tone: 'muted', label: '복구 대기' }
  if (down.has(node.id)) return { tone: 'bad', label: '장애 감지' }
  return { tone: 'good', label: '정상' }
}

function NodeDetails({ node, workloads, data, collection, requestedDown, onPrepareAudit, restoreStep, onRestoreDb }: Omit<OverviewProps, 'latestReport' | 'onViewReport'> & {
  node: ServerNode; workloads: readonly string[]
}) {
  const { local, cloud: { databaseRoute: db } } = data
  const restored = restoreStep === RESTORE_STEPS.length
  const state = nodeState(node, collection.downNodes, restored)
  const scopes = scopesForNode(node)
  const awaitingRestore = collection.downNodes.has(db.primaryNodeId) && [db.primaryNodeId, db.restoreNodeId].includes(node.id)
  const compute = node.location === local.id ? 'VMware' : 'EC2'

  return (
    <div className="console-inspector-body">
      <div className="console-selected-service"><WorkloadMark names={workloads} /><div><h3>{workloads.join(' · ') || compute}</h3><p>{node.name ?? node.id}</p></div>
        {workloads.length > 0 && <span className="flow-compute-label">{compute}</span>}<ResourceMark status={state} /></div>
      <div className="console-live-detail">
        {(node.scan || [db.primaryNodeId, db.restoreNodeId].includes(node.id)) && <div className="node-actions">
            {node.scan && <button type="button" className="btn btn-outline ops-button" onClick={() => onPrepareAudit(node.id)}><ShieldCheck size={16} aria-hidden="true" />이 노드 점검</button>}
            {node.scan && node.services.some(({ scope }) => scope === 'nginx') && <button type="button" className="btn btn-outline ops-button" onClick={() => onPrepareAudit(node.id, 'nginx')}>Nginx 점검</button>}
            {[db.primaryNodeId, db.restoreNodeId].includes(node.id) && <a className="btn btn-outline ops-button" href={incidentHref(false)}><Activity size={15} aria-hidden="true" />장애 타임라인</a>}
          </div>}
        <dl className="console-resource-facts">
          <div><dt>서비스 헬스체크</dt><dd><ResourceMark status={state} /></dd></div>
          <div><dt>서버 환경</dt><dd>{osForNode(node)}</dd></div>
        </dl>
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
        {(!node.standby || restored) && <details className="detail-disclosure">
          <summary>서비스·점검 범위 <ChevronDown size={16} aria-hidden="true" /></summary>
          <div className="service-list">
            <p className="subtle">{osForNode(node)}</p>
            <ul>{node.services.map((service) => <li key={service.name}><strong>{service.name}</strong><small>{service.evidence}</small></li>)}</ul>
            {scopes.length > 0 && <div aria-label="자동 선택된 점검 범위"><AuditScopeTags scopes={scopes} /></div>}
          </div>
        </details>}
      </div>
    </div>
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
  const { data, collection } = props
  const [selection, setSelection] = useState<ResourceSelection>()
  const [deployment, setDeployment] = useState<number | null>(() =>
    window.sessionStorage.getItem('albatross:demo-deployed') === 'yes' ? demoStageCount : null)
  const [revealing, setRevealing] = useState(false)
  const deployed = deployment === demoStageCount
  useEffect(() => {
    if (deployment === null || deployed) return
    const timer = window.setTimeout(() => {
      const next = deployment + 1
      if (next === demoStageCount) window.sessionStorage.setItem('albatross:demo-deployed', 'yes')
      setDeployment(next)
    }, 1500)
    return () => window.clearTimeout(timer)
  }, [deployment, deployed])
  useEffect(() => {
    if (!deployed || !revealing) return
    const timer = window.setTimeout(() => setRevealing(false), 800)
    return () => window.clearTimeout(timer)
  }, [deployed, revealing])
  const { inventory, traffic, local } = demoArchitecture(data, deployment, collection.downNodes)
  const serviceNamesByNode = new Map(data.nodes.map(({ id, services }) => [id, serviceNames(services.map(({ name }) => name))] as const))
  const databaseId = inventory.database_route?.target_id
  const databaseLinks = databaseId ? inventory.instances.filter(({ id }) => serviceNamesByNode.get(id)?.includes('FastAPI'))
    .map(({ id }) => ({ appId: id, databaseId })) : []
  const node = selection?.kind === 'node' ? data.nodes.find(({ id }) => id === selection.id) : undefined
  const instance = [...inventory.instances, ...local].find(({ id }) => id === node?.id)
  const failures = props.latestReport.findings.filter(({ status }) => status === 'fail').length
  const restored = props.restoreStep === RESTORE_STEPS.length
  const states = data.nodes.map((item) => nodeState(item, collection.downNodes, restored))
  const active = states.filter((state) => state.tone === 'good').length
  const standby = states.filter((state) => state.tone === 'muted').length
  const unavailable = states.length - active - standby
  const pending = node ? collection.downNodes.has(node.id) !== props.requestedDown.has(node.id) : false
  const fault = node ? props.faultKinds.get(node.id) : undefined
  const stopRequested = node && props.requestedDown.has(node.id)
  const serverDown = Boolean(node && fault === 'server' && collection.downNodes.has(node.id))

  function close() {
    setSelection(undefined)
    if (selection) window.requestAnimationFrame(() => document.getElementById('topology-' + selection.kind + ':' + selection.id)?.focus({ preventScroll: true }))
  }

  return <div className="page overview-page console-overview">
    <header className="page-heading">
      <div><h1 tabIndex={-1}>운영 현황</h1><p>{data.cloud.region} · {data.local.name}</p></div>
      <button className="btn btn-outline ops-button" type="button" onClick={() => props.onPrepareAudit()}><ShieldCheck size={16} aria-hidden="true" />새 CCE 점검</button>
    </header>
    <StackSelector stacks={[{ stack_id: 'demo-aws', display_name: data.cloud.name + ' 데모', os: null,
      project: inventory.project, region: inventory.region, vpc_id: inventory.vpc?.id ?? null }]} active="demo-aws" onSelect={() => {}} />
    {(!deployed || revealing) && <TerraformProgress inventory={inventory} demoStage={deployment} onDemoStart={() => { close(); setRevealing(true); setDeployment(0) }} />}
    {deployed && <section className="summary-strip overview-summary" aria-label="운영 요약">
      <section className="stat"><h2>등록된 서버</h2><div className="stat-value">{data.nodes.length}<span>대</span></div>
        <p>AWS {inventory.instances.length} · VMware {local.length}</p></section>
      <section className="stat fleet-stat"><h2>서비스 헬스체크</h2><div className="stat-value">{active}<span> / {states.length}</span></div>
        <FleetStatusBar segments={[{ tone: 'good', count: active }, { tone: 'muted', count: standby }, { tone: 'bad', count: unavailable }]} /></section>
      <button className="stat stat-link" type="button" title={formatDateTime(props.latestReport.createdAt)} onClick={props.onViewReport}>
        <span className="stat-label">점검 미충족</span><span className="stat-value">{failures}<span>건</span></span><span className="stat-caption">현재 CCE 결과<ArrowUpRight size={14} aria-hidden="true" /></span>
      </button>
    </section>}
    {deployment !== null && <OverviewWorkbench selection={selection} onClose={close} map={
      <ArchitectureMap inventory={inventory} traffic={traffic} local={deployed ? local : []}
        serviceNamesByNode={serviceNamesByNode} databaseLinks={databaseLinks} selection={selection} onSelect={setSelection}
        nodeStatus={(item) => {
          const original = data.nodes.find(({ id }) => id === item.id)
          return { compute: computeStatus(item),
            service: item.state !== 'pending' && original ? nodeState(original, collection.downNodes, restored) : undefined }
        }} />}>
      {node && instance ? <>
        <NodeDetails {...props} node={node} workloads={serviceNamesByNode.get(node.id) ?? []} />
        <ServerMetrics key={node.id} nodeId={node.id} load={loadDemoMetrics} paused={serverDown} />
        {node.drill && deployed && <div className="console-demo-actions">
          {stopRequested ? <button type="button" className="btn btn-outline ops-button" disabled={pending || (node.id === data.cloud.databaseRoute.primaryNodeId && props.restoreStep !== null)}
            onClick={() => props.onToggleNode(node.id)}><Play size={15} aria-hidden="true" />{fault === 'server' ? '서버 복구' : '서비스 다시 시작'}</button> : <>
            <button type="button" className="btn btn-outline ops-button" disabled={pending} onClick={() => props.onToggleNode(node.id, 'service')}><Square size={15} aria-hidden="true" />서비스 중단</button>
            <button type="button" className="btn btn-outline ops-button" disabled={pending} onClick={() => props.onToggleNode(node.id, 'server')}><ServerOff size={15} aria-hidden="true" />서버 장애</button>
          </>}
          <span className="subtle">모의 동작</span>{pending && <p className="subtle" role="status">다음 수집 대기</p>}
        </div>}
      </> : selection && <NetworkInspector selection={selection} inventory={inventory} traffic={traffic} onSelect={setSelection} />}
    </OverviewWorkbench>}
    {deployed && <Alerts alerts={collection.alerts} nodes={data.nodes} />}
  </div>
}
