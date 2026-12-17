import { useEffect, useState } from 'react' /* 시연용 현황에 필요한 React 기능을 불러온다 */
import { Activity, ArrowUpRight, Bell, BellOff, Check, ChevronDown, Database, Play, ServerOff, ShieldCheck, Square, TriangleAlert } from 'lucide-react' /* 시연용 현황에 쓸 아이콘을 선택한다 */
import { formatDateTime, formatTime, osForNode, RESTORE_STEPS, scopesForNode } from './demo' /* 시연용 현황에 필요한 demo 모듈을 불러온다 */
import { AuditScopeTags } from '../audit/AuditCheckPlan' /* 시연용 현황에 필요한 AuditCheckPlan 모듈을 불러온다 */
import type { ScanScope } from '../audit/auditApi' /* auditApi에서 타입 정보만 가져온다 */
import type { Alert, DemoEnvironment, DrillCollection, Report, ServerNode } from './demo' /* demo에서 타입 정보만 가져온다 */
import { loadDemoMetrics } from './demoData' /* 시연용 현황에 필요한 demoData 모듈을 불러온다 */
import { incidentHref } from '../incidents/incidentData' /* 시연용 현황에 필요한 incidentData 모듈을 불러온다 */
import { ArchitectureMap, NetworkInspector } from '../overview/ArchitectureMap' /* 시연용 현황에 필요한 ArchitectureMap 모듈을 불러온다 */
import { computeStatus } from '../monitoring/monitoringStatus' /* 시연용 현황에 필요한 monitoringStatus 모듈을 불러온다 */
import type { ResourceSelection } from '../overview/ArchitectureMap' /* ArchitectureMap에서 타입 정보만 가져온다 */
import { OverviewWorkbench } from '../overview/OverviewWorkbench' /* 시연용 현황에 필요한 OverviewWorkbench 모듈을 불러온다 */
import { ServerMetrics } from '../monitoring/ServerMetrics' /* 시연용 현황에 필요한 ServerMetrics 모듈을 불러온다 */
import { demoStageCount, TerraformProgress } from '../terraform/TerraformProgress' /* 시연용 현황에 필요한 TerraformProgress 모듈을 불러온다 */
import { demoArchitecture } from './demoArchitecture' /* 시연용 현황에 필요한 demoArchitecture 모듈을 불러온다 */
import { StackSelector } from '../stacks/StackSelector' /* 시연용 현황에 필요한 StackSelector 모듈을 불러온다 */
import { FleetStatusBar, ResourceMark, StatusMark, WorkloadMark } from '../../components/visuals' /* 시연용 현황에 필요한 visuals 모듈을 불러온다 */
import type { Tone } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */
import { serviceNames } from '../overview/workloadIdentity' /* 시연용 현황에 필요한 workloadIdentity 모듈을 불러온다 */

type OverviewProps = { /* 시연용 현황에서 사용할 OverviewProps 타입을 정의한다 */
  data: DemoEnvironment /* 데이터 항목에 대응하는 값을 지정한다 */
  collection: DrillCollection /* collection 항목에 대응하는 값을 지정한다 */
  requestedDown: ReadonlySet<string> /* requestedDown 항목에 대응하는 값을 지정한다 */
  onToggleNode: (id: string, kind?: 'service' | 'server') => void /* onToggleNode 호출에 필요한 인수를 정한다 */
  faultKinds: ReadonlyMap<string, 'service' | 'server'> /* faultKinds 항목에 대응하는 값을 지정한다 */
  restoreStep: number | null /* 복원 단계 항목에 대응하는 값을 지정한다 */
  onRestoreDb: () => void /* onRestoreDb 호출에 필요한 인수를 정한다 */
  latestReport: Report /* 최근 보고서 항목에 대응하는 값을 지정한다 */
  onViewReport: () => void /* onViewReport 호출에 필요한 인수를 정한다 */
  onPrepareAudit: (id?: string, scope?: ScanScope) => void /* onPrepareAudit 호출에 필요한 인수를 정한다 */
} /* OverviewProps의 처리 범위를 닫는다 */

function nodeState(node: ServerNode, down: ReadonlySet<string>, restored: boolean): { tone: Tone; label: string } { /* 노드, down을 받아 시연용 현황의 nodeState 작업을 처리한다 */
  if (node.standby && !restored) return { tone: 'muted', label: '복구 대기' } /* node.standby 조건에 해당하면 여기서 결과를 반환한다 */
  if (down.has(node.id)) return { tone: 'bad', label: '장애 감지' } /* down.has 조건에 해당하면 여기서 결과를 반환한다 */
  return { tone: 'good', label: '정상' } /* 시연용 현황 처리 결과를 호출부에 반환한다 */
} /* nodeState의 처리 범위를 닫는다 */

function NodeDetails({ node, workloads, data, collection, requestedDown, onPrepareAudit, restoreStep, onRestoreDb }: Omit<OverviewProps, 'latestReport' | 'onViewReport'> & { /* 시연용 현황의 NodeDetails을 화면에 구성한다 */
  node: ServerNode; workloads: readonly string[] /* 노드 항목에 대응하는 값을 지정한다 */
}) { /* NodeDetails의 처리 단계를 마친다 */
  const { local, cloud: { databaseRoute: db } } = data /* const을 NodeDetails 처리에 사용한다 */
  const restored = restoreStep === RESTORE_STEPS.length /* 복구 값을 결정할 조건을 비교한다 */
  const state = nodeState(node, collection.downNodes, restored) /* nodeState 호출 결과를 상태 값으로 사용한다 */
  const scopes = scopesForNode(node) /* scopesForNode 호출 결과를 scopes 값으로 사용한다 */
  const awaitingRestore = collection.downNodes.has(db.primaryNodeId) && [db.primaryNodeId, db.restoreNodeId].includes(node.id) /* awaitingRestore 값을 결정할 조건을 비교한다 */
  const compute = node.location === local.id ? 'VMware' : 'EC2' /* compute 값을 결정할 조건을 비교한다 */

  return ( /* 시연용 현황 처리 결과를 호출부에 반환한다 */
    <div className="console-inspector-body">{/* 시연용 현황 영역을 배치한다 */}
      <div className="console-selected-service"><WorkloadMark names={workloads} /><div><h3>{workloads.join(' · ') || compute}</h3><p>{node.name ?? node.id}</p></div>{/* 시연용 현황 영역을 배치한다 */}
        {workloads.length > 0 && <span className="flow-compute-label">{compute}</span>}<ResourceMark status={state} /></div>{/* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */}
      <div className="console-live-detail">{/* 시연용 현황 영역을 배치한다 */}
        {(node.scan || [db.primaryNodeId, db.restoreNodeId].includes(node.id)) && <div className="node-actions">{/* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */}
            {node.scan && <button type="button" className="btn btn-outline ops-button" onClick={() => onPrepareAudit(node.id)}><ShieldCheck size={16} aria-hidden="true" />이 노드 점검</button>}{/* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */}
            {node.scan && node.services.some(({ scope }) => scope === 'nginx') && <button type="button" className="btn btn-outline ops-button" onClick={() => onPrepareAudit(node.id, 'nginx')}>Nginx 점검</button>}{/* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */}
            {[db.primaryNodeId, db.restoreNodeId].includes(node.id) && <a className="btn btn-outline ops-button" href={incidentHref(false)}><Activity size={15} aria-hidden="true" />장애 타임라인</a>}{/* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */}
          </div>}{/* 시연용 현황 영역을 닫는다 */}
        <dl className="console-resource-facts">{/* 시연용 현황 설명 목록을 배치한다 */}
          <div><dt>서비스 헬스체크</dt><dd><ResourceMark status={state} /></dd></div>{/* ‘서비스 헬스체크’ 영역을 표시한다 */}
          <div><dt>서버 환경</dt><dd>{osForNode(node)}</dd></div>{/* ‘서버 환경’ 영역을 표시한다 */}
        </dl>{/* 시연용 현황 설명 목록을 닫는다 */}
        {awaitingRestore && ( /* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */
          <div className="db-recovery">{/* 시연용 현황 영역을 배치한다 */}
            {restoreStep === null ? ( /* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */
              <button type="button" className="btn btn-outline ops-button" disabled={!requestedDown.has(db.primaryNodeId)} onClick={onRestoreDb}><Database size={15} aria-hidden="true" />백업 복구 시연</button> /* ‘백업 복구 시연’ 버튼을 표시한다 */
            ) : ( /* NodeDetails의 인수 구성을 마친다 */
              <ol aria-label="DB 복구 진행" aria-live="polite">{/* 시연용 현황 순서 목록을 배치한다 */}
                {RESTORE_STEPS.map((step, index) => ( /* 복원 단계 목록을 순서대로 화면에 표시한다 */
                  <li key={step} aria-current={index === restoreStep ? 'step' : undefined}>{/* 시연용 현황 목록 항목을 배치한다 */}
                    <StatusMark tone={index < restoreStep ? 'good' : index === restoreStep ? 'blue' : 'muted'} />{/* 시연용 현황에서 StatusMark을 렌더링한다 */}
                    {step}<span className="visually-hidden">{index < restoreStep ? ' 완료' : index === restoreStep ? ' 진행 중' : ' 대기'}</span>{/* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */}
                  </li> /* 시연용 현황 목록 항목을 닫는다 */
                ))}{/* NodeDetails의 처리 범위를 닫는다 */}
              </ol> /* 시연용 현황 순서 목록을 닫는다 */
            )}{/* NodeDetails의 처리 범위를 닫는다 */}
          </div> /* 시연용 현황 영역을 닫는다 */
        )}{/* NodeDetails의 처리 범위를 닫는다 */}
        {(!node.standby || restored) && <details className="detail-disclosure">{/* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */}
          <summary>서비스·점검 범위 <ChevronDown size={16} aria-hidden="true" /></summary>{/* ‘서비스·점검 범위’ 펼침 제목을 표시한다 */}
          <div className="service-list">{/* 시연용 현황 영역을 배치한다 */}
            <p className="subtle">{osForNode(node)}</p>{/* 시연용 현황 문단을 배치한다 */}
            <ul>{node.services.map((service) => <li key={service.name}><strong>{service.name}</strong><small>{service.evidence}</small></li>)}</ul>{/* 시연용 현황 목록을 배치한다 */}
            {scopes.length > 0 && <div aria-label="자동 선택된 점검 범위"><AuditScopeTags scopes={scopes} /></div>}{/* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */}
          </div>{/* 시연용 현황 영역을 닫는다 */}
        </details>}{/* 시연용 현황 상세 영역을 닫는다 */}
      </div>{/* 시연용 현황 영역을 닫는다 */}
    </div> /* 시연용 현황 영역을 닫는다 */
  ) /* NodeDetails의 인수 구성을 마친다 */
} /* NodeDetails의 처리 범위를 닫는다 */

function Alerts({ alerts, nodes }: { alerts: Alert[]; nodes: ServerNode[] }) { /* 시연용 현황의 Alerts을 화면에 구성한다 */
  return ( /* 시연용 현황 처리 결과를 호출부에 반환한다 */
    <section className="card panel alerts-panel" aria-labelledby="alerts-title">{/* 시연용 현황 구역을 배치한다 */}
      <header className="panel-heading"><h2 id="alerts-title"><Bell size={16} aria-hidden="true" />Grafana 알림</h2><span className="subtle mono">{alerts.length}건</span></header>{/* 시연용 현황의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      <div aria-live="polite" aria-relevant="additions text">{/* 시연용 현황 영역을 배치한다 */}
        {alerts.length === 0 ? <p className="empty-inline alert-empty"><BellOff size={16} aria-hidden="true" />알림 없음</p> : ( /* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */
          <ul className="alert-list">{/* 시연용 현황 목록을 배치한다 */}
            {alerts.map(({ at, nodeId, running }) => { /* alerts을 순서대로 화면에 표시한다 */
              const node = nodes.find(({ id }) => id === nodeId) /* 노드 조건을 만족하는 항목을 찾는다 */
              return <li key={`${nodeId}:${at}`}>{/* 시연용 현황 목록 항목을 배치한다 */}
                <span className={`alert-icon ${running ? 'good' : 'bad'}`}>{running ? <Check size={17} aria-hidden="true" /> : <TriangleAlert size={17} aria-hidden="true" />}</span>{/* 시연용 현황의 장식 요소를 화면 읽기 순서에서 뺀다 */}
                <div><strong>{node?.name ?? nodeId} {running ? '복구' : '장애 감지'}</strong><small className="mono">{node?.services.map((service) => service.name).join(' · ')}</small></div>{/* 시연용 현황 영역을 배치한다 */}
                <time className="mono" dateTime={new Date(at).toISOString()}>{formatTime(at)} KST</time>{/* 시연용 현황 시각을 배치한다 */}
              </li> /* 시연용 현황 목록 항목을 닫는다 */
            })}{/* Alerts의 처리 범위를 닫는다 */}
          </ul> /* 시연용 현황 목록을 닫는다 */
        )}{/* Alerts의 처리 범위를 닫는다 */}
      </div>{/* 시연용 현황 영역을 닫는다 */}
    </section> /* 시연용 현황 구역을 닫는다 */
  ) /* Alerts의 인수 구성을 마친다 */
} /* Alerts의 처리 범위를 닫는다 */

export function Overview(props: OverviewProps) { /* 시연용 현황의 Overview를 화면에 구성한다 */
  const { data, collection } = props /* 시연용 현황의 데이터를 정한다 */
  const [selection, setSelection] = useState<ResourceSelection>() /* 선택 정보를 화면 상태로 두고 갱신 함수를 받는다 */
  const [deployment, setDeployment] = useState<number | null>(() => /* 배포를 화면 상태로 두고 갱신 함수를 받는다 */
    window.sessionStorage.getItem('albatross:demo-deployed') === 'yes' ? demoStageCount : null) /* 시연용 현황에서 getItem을 호출한다 */
  const [revealing, setRevealing] = useState(false) /* revealing을 화면 상태로 두고 갱신 함수를 받는다 */
  const deployed = deployment === demoStageCount /* 배포된 값을 결정할 조건을 비교한다 */
  useEffect(() => { /* 시연용 현황 상태와 외부 동작을 동기화한다 */
    if (deployment === null || deployed) return /* 배포 값이 있는지 확인한다 */
    const timer = window.setTimeout(() => { /* 타이머 타이머로 다음 처리를 예약한다 */
      const next = deployment + 1 /* 시연용 현황의 다음을 정한다 */
      if (next === demoStageCount) window.sessionStorage.setItem('albatross:demo-deployed', 'yes') /* 다음 값이 비교 기준과 일치하는지 확인한다 */
      setDeployment(next) /* 배포를 새 상태로 갱신한다 */
    }, 1500) /* Overview의 처리 단계를 마친다 */
    return () => window.clearTimeout(timer) /* 기존 시연용 현황 예약을 취소해 중복 실행을 막는다 */
  }, [deployment, deployed]) /* 시연용 현황에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  useEffect(() => { /* 시연용 현황 상태와 외부 동작을 동기화한다 */
    if (!deployed || !revealing) return /* 배포된 조건이 성립하지 않는 경우를 처리한다 */
    const timer = window.setTimeout(() => setRevealing(false), 800) /* 타이머 타이머로 다음 처리를 예약한다 */
    return () => window.clearTimeout(timer) /* 기존 시연용 현황 예약을 취소해 중복 실행을 막는다 */
  }, [deployed, revealing]) /* 시연용 현황에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  const { inventory, traffic, local } = demoArchitecture(data, deployment, collection.downNodes) /* demoArchitecture 호출 결과를 인벤토리 값으로 사용한다 */
  const serviceNamesByNode = new Map(data.nodes.map(({ id, services }) => [id, serviceNames(services.map(({ name }) => name))] as const)) /* serviceNamesByNode 항목을 키별로 관리한다 */
  const databaseId = inventory.database_route?.target_id /* 시연용 현황의 데이터베이스 ID를 정한다 */
  const databaseLinks = databaseId ? inventory.instances.filter(({ id }) => serviceNamesByNode.get(id)?.includes('FastAPI')) /* 데이터베이스 연결 목록 조건에 맞는 항목만 남긴다 */
    .map(({ id }) => ({ appId: id, databaseId })) : [] /* 시연용 현황에서 map을 호출한다 */
  const node = selection?.kind === 'node' ? data.nodes.find(({ id }) => id === selection.id) : undefined /* 노드 조건을 만족하는 항목을 찾는다 */
  const instance = [...inventory.instances, ...local].find(({ id }) => id === node?.id) /* 인스턴스 조건을 만족하는 항목을 찾는다 */
  const failures = props.latestReport.findings.filter(({ status }) => status === 'fail').length /* failures 조건에 맞는 항목만 남긴다 */
  const restored = props.restoreStep === RESTORE_STEPS.length /* 복구 값을 결정할 조건을 비교한다 */
  const states = data.nodes.map((item) => nodeState(item, collection.downNodes, restored)) /* 각 항목을 변환해 states을 만든다 */
  const active = states.filter((state) => state.tone === 'good').length /* 활성 조건에 맞는 항목만 남긴다 */
  const standby = states.filter((state) => state.tone === 'muted').length /* Standby 조건에 맞는 항목만 남긴다 */
  const unavailable = states.length - active - standby /* 항목 수를 읽어 unavailable 계산에 쓴다 */
  const pending = node ? collection.downNodes.has(node.id) !== props.requestedDown.has(node.id) : false /* 대기 중인 값을 결정할 조건을 비교한다 */
  const fault = node ? props.faultKinds.get(node.id) : undefined /* 조건에 맞춰 fault을 선택한다 */
  const stopRequested = node && props.requestedDown.has(node.id) /* stopRequested 값을 결정할 조건을 비교한다 */
  const serverDown = Boolean(node && fault === 'server' && collection.downNodes.has(node.id)) /* serverDown 값을 결정할 조건을 비교한다 */

  function close() { /* 시연용 현황에서 close 작업을 처리한다 */
    setSelection(undefined) /* 선택 정보를 새 상태로 갱신한다 */
    if (selection) window.requestAnimationFrame(() => document.getElementById('topology-' + selection.kind + ':' + selection.id)?.focus({ preventScroll: true })) /* 선택 정보 조건에 따라 시연용 현황 처리를 나눈다 */
  } /* close의 처리 범위를 닫는다 */

  return <div className="page overview-page console-overview">{/* 시연용 현황 영역을 배치한다 */}
    <header className="page-heading">{/* 시연용 현황 머리글을 배치한다 */}
      <div><h1 tabIndex={-1}>운영 현황</h1><p>{data.cloud.region} · {data.local.name}</p></div>{/* ‘운영 현황’ 영역을 표시한다 */}
      <button className="btn btn-outline ops-button" type="button" onClick={() => props.onPrepareAudit()}><ShieldCheck size={16} aria-hidden="true" />새 CCE 점검</button>{/* ‘새 CCE 점검’ 버튼을 표시한다 */}
    </header>{/* 시연용 현황 머리글을 닫는다 */}
    <StackSelector stacks={[{ stack_id: 'demo-aws', display_name: data.cloud.name + ' 데모', os: null, /* 시연용 현황에서 StackSelector을 렌더링한다 */
      project: inventory.project, region: inventory.region, vpc_id: inventory.vpc?.id ?? null }]} active="demo-aws" onSelect={() => {}} />{/* 프로젝트 값을 결정할 조건을 비교한다 */}
    {(!deployed || revealing) && <TerraformProgress inventory={inventory} demoStage={deployment} onDemoStart={() => { close(); setRevealing(true); setDeployment(0) }} />}{/* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */}
    {deployed && <section className="summary-strip overview-summary" aria-label="운영 요약">{/* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */}
      <section className="stat"><h2>AWS 인스턴스</h2><div className="stat-value">{inventory.instances.length}<span>대</span></div></section>{/* ‘대’ 구역을 표시한다 */}
      <section className="stat fleet-stat"><h2>서비스 헬스체크</h2><div className="stat-value">{active}<span> / {states.length}</span></div>{/* ‘서비스 헬스체크’ 구역을 표시한다 */}
        <FleetStatusBar segments={[{ tone: 'good', count: active }, { tone: 'muted', count: standby }, { tone: 'bad', count: unavailable }]} /></section>{/* 시연용 현황에서 FleetStatusBar을 렌더링한다 */}
      <button className="stat stat-link" type="button" title={formatDateTime(props.latestReport.createdAt)} onClick={props.onViewReport}>{/* 시연용 현황 작업 버튼을 화면에 배치한다 */}
        <span className="stat-label">점검 미충족</span><span className="stat-value">{failures}<span>건</span></span><span className="stat-caption">현재 CCE 결과<ArrowUpRight size={14} aria-hidden="true" /></span>{/* ‘점검 미충족’ 문구를 표시한다 */}
      </button>{/* 시연용 현황 버튼을 닫는다 */}
    </section>}{/* 시연용 현황 구역을 닫는다 */}
    {deployment !== null && <OverviewWorkbench selection={selection} onClose={close} map={ /* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */
      <ArchitectureMap inventory={inventory} traffic={traffic} local={deployed ? local : []} /* 시연용 현황에서 ArchitectureMap을 렌더링한다 */
        serviceNamesByNode={serviceNamesByNode} databaseLinks={databaseLinks} selection={selection} onSelect={setSelection} /* serviceNamesByNode를 하위 컴포넌트에 전달한다 */
        nodeStatus={(item) => { /* 노드 상태를 하위 컴포넌트에 전달한다 */
          const original = data.nodes.find(({ id }) => id === item.id) /* original 조건을 만족하는 항목을 찾는다 */
          return { compute: computeStatus(item), /* 시연용 현황 처리 결과를 호출부에 반환한다 */
            service: item.state !== 'pending' && original ? nodeState(original, collection.downNodes, restored) : undefined } /* 서비스 항목에 대응하는 값을 지정한다 */
        }} />}>{/* Overview의 처리 범위를 닫는다 */}
      {node && instance ? <>{/* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */}
        <NodeDetails {...props} node={node} workloads={serviceNamesByNode.get(node.id) ?? []} />{/* 시연용 현황에서 NodeDetails을 렌더링한다 */}
        <ServerMetrics key={node.id} nodeId={node.id} load={loadDemoMetrics} paused={serverDown} />{/* 시연용 현황에서 ServerMetrics을 렌더링한다 */}
        {node.drill && deployed && <div className="console-demo-actions">{/* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */}
          {stopRequested ? <button type="button" className="btn btn-outline ops-button" disabled={pending || (node.id === data.cloud.databaseRoute.primaryNodeId && props.restoreStep !== null)} /* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */
            onClick={() => props.onToggleNode(node.id)}><Play size={15} aria-hidden="true" />{fault === 'server' ? '서버 복구' : '서비스 다시 시작'}</button> : <>{/* 시연용 현황에서 클릭할 때 처리할 작업을 연결한다 */}
            <button type="button" className="btn btn-outline ops-button" disabled={pending} onClick={() => props.onToggleNode(node.id, 'service')}><Square size={15} aria-hidden="true" />서비스 중단</button>{/* ‘서비스 중단’ 버튼을 표시한다 */}
            <button type="button" className="btn btn-outline ops-button" disabled={pending} onClick={() => props.onToggleNode(node.id, 'server')}><ServerOff size={15} aria-hidden="true" />서버 장애</button>{/* ‘서버 장애’ 버튼을 표시한다 */}
          </>}{/* 시연용 현황에서 여러 요소를 추가 태그 없이 묶는다 */}
          <span className="subtle">모의 동작</span>{pending && <p className="subtle" role="status">다음 수집 대기</p>}{/* ‘모의 동작’ 문구를 표시한다 */}
        </div>}{/* 시연용 현황 영역을 닫는다 */}
      </> : selection && <NetworkInspector selection={selection} inventory={inventory} traffic={traffic} onSelect={setSelection} />}{/* 시연용 현황에서 여러 요소를 추가 태그 없이 묶는다 */}
    </OverviewWorkbench>}{/* 시연용 현황 OverviewWorkbench을 닫는다 */}
    {deployed && <Alerts alerts={collection.alerts} nodes={data.nodes} />}{/* 표시 조건에 맞는 시연용 현황 내용만 렌더링한다 */}
  </div> /* 시연용 현황 영역을 닫는다 */
} /* Overview의 처리 범위를 닫는다 */
