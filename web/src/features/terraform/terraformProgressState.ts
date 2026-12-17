import type { AwsInventory, AwsSubnet } from '../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import type { TrafficSnapshot } from '../../observations/trafficData' /* trafficData에서 타입 정보만 가져온다 */

const stageKinds = { /* 구성 단계의 stageKinds을 정한다 */
  vpc: ['vpc', 'aws_vpc'], /* VPC 항목에 대응하는 값을 지정한다 */
  subnet: ['subnet', 'aws_subnet', 'route_table', 'aws_route_table'], /* 서브넷 항목에 대응하는 값을 지정한다 */
  nat: ['nat', 'nat_gateway', 'aws_nat_gateway'], /* nat 항목에 대응하는 값을 지정한다 */
  ec2: ['ec2', 'instance', 'aws_instance'], /* EC2 항목에 대응하는 값을 지정한다 */
  alb: ['alb', 'load_balancer', 'aws_lb', 'target_group', 'aws_lb_target_group'], /* ALB 항목에 대응하는 값을 지정한다 */
} /* 구성 단계의 처리 범위를 닫는다 */
const presentInstanceStates = new Set(['pending', 'running', 'stopping', 'stopped']) /* presentInstanceStates 항목의 중복을 없앤다 */
const albEdgeKinds = new Set(['alb', 'load_balancer', 'aws_lb']) /* albEdgeKinds 항목의 중복을 없앤다 */
export type TerraformStage = keyof typeof stageKinds /* 구성 단계에서 사용할 TerraformStage 타입을 정의한다 */

export type TerraformEvent = { /* 구성 단계에서 사용할 TerraformEvent 타입을 정의한다 */
  seq: number /* seq 항목에 대응하는 값을 지정한다 */
  status: string /* 상태 항목에 대응하는 값을 지정한다 */
  step?: string /* 단계 항목에 대응하는 값을 지정한다 */
  resource_address?: string | null /* 리소스 주소 항목에 대응하는 값을 지정한다 */
  observed_at?: string /* 관측 시각 항목에 대응하는 값을 지정한다 */
  aws_id?: string | null /* AWS ID 항목에 대응하는 값을 지정한다 */
  evidence?: string | null /* 판정 근거 항목에 대응하는 값을 지정한다 */
} /* TerraformEvent의 처리 범위를 닫는다 */

export type TerraformRun = { /* 구성 단계에서 사용할 TerraformRun 타입을 정의한다 */
  run_id: string /* 실행 ID 항목에 대응하는 값을 지정한다 */
  stack_id: string /* 스택 ID 항목에 대응하는 값을 지정한다 */
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'canceled' | 'cancelled' /* 상태 항목에 대응하는 값을 지정한다 */
  updated_at: string /* 수정 시각 항목에 대응하는 값을 지정한다 */
  finished_at?: string | null /* 종료 시각 항목에 대응하는 값을 지정한다 */
  revision?: string /* 리비전 항목에 대응하는 값을 지정한다 */
  result_revision?: string | null /* 결과 리비전 항목에 대응하는 값을 지정한다 */
  source?: string /* 원본 항목에 대응하는 값을 지정한다 */
  events?: TerraformEvent[] /* 이벤트 목록 항목에 대응하는 값을 지정한다 */
} /* TerraformRun의 처리 범위를 닫는다 */

export type ExpectedTopology = { /* 구성 단계에서 사용할 ExpectedTopology 타입을 정의한다 */
  stack_id: string /* 스택 ID 항목에 대응하는 값을 지정한다 */
  revision: string /* 리비전 항목에 대응하는 값을 지정한다 */
  source?: 'terraform-state' | 'terraform-expected' /* 원본 항목에 대응하는 값을 지정한다 */
  resources: { key?: string; kind: string; enabled: boolean; aws_id?: string | null }[] /* 리소스 목록 항목에 대응하는 값을 지정한다 */
  links?: { from_key: string; to_key: string; kind: string }[] /* 연결 목록 항목에 대응하는 값을 지정한다 */
  nginx_access?: Record<string, { url: string; edge_arn?: string | null; group_arn?: string | null; vpc_id?: string | null }> /* Nginx 접속 항목에 대응하는 값을 지정한다 */
} /* ExpectedTopology의 처리 범위를 닫는다 */

export type PhaseState = 'ready' | 'checking' | 'failed' | 'waiting' | 'skipped' /* 구성 단계에서 사용할 PhaseState 타입을 정의한다 */
export const terraformVerificationWindow = 45_000 /* 구성 단계의 terraformVerificationWindow를 정한다 */

// A completed run is stable only within the same stack and revision.
export function sameCompletedRun(summary: TerraformRun, detail?: TerraformRun) { /* 요약, 상세 정보를 받아 구성 단계의 sameCompletedRun 작업을 처리한다 */
  return Boolean(detail?.events && !terraformRunActive(summary) /* Boolean 호출 결과를 반환한다 */
    && detail.stack_id === summary.stack_id && detail.run_id === summary.run_id /* detail.stack_id 조건도 함께 만족해야 한다 */
    && detail.status === summary.status && detail.updated_at === summary.updated_at /* detail.status 조건도 함께 만족해야 한다 */
    && detail.revision === summary.revision && detail.result_revision === summary.result_revision) /* detail.revision 조건도 함께 만족해야 한다 */
} /* sameCompletedRun의 처리 범위를 닫는다 */

export function terraformFinishedAt(run?: TerraformRun) { /* 실행을 받아 구성 단계의 terraformFinishedAt 작업을 처리한다 */
  return Date.parse(run?.finished_at ?? run?.updated_at ?? '') /* parse 호출 결과를 반환한다 */
} /* terraformFinishedAt의 처리 범위를 닫는다 */

export function terraformRunActive(run?: TerraformRun) { /* 실행을 받아 구성 단계의 terraformRunActive 작업을 처리한다 */
  return run?.status === 'running' || run?.status === 'queued' /* 구성 단계의 조건 충족 여부를 반환한다 */
} /* terraformRunActive의 처리 범위를 닫는다 */

function appliedVpc(run?: TerraformRun) { /* 실행을 받아 구성 단계의 appliedVpc 작업을 처리한다 */
  return run?.source === 'vmware-cli' && run.status === 'succeeded' /* 구성 단계의 조건 충족 여부를 반환한다 */
    ? run.events?.find(({ step, status, aws_id }) => step === 'apply_complete' && status === 'succeeded' && aws_id?.startsWith('vpc-'))?.aws_id /* 구성 단계 조건이 참일 때 사용할 값을 정한다 */
    : undefined /* 구성 단계 조건이 거짓일 때 사용할 값을 정한다 */
} /* appliedVpc의 처리 범위를 닫는다 */

export function terraformOperation(run?: TerraformRun) { /* 실행을 받아 구성 단계의 terraformOperation 작업을 처리한다 */
  return run?.source === 'dashboard' ? run.events?.find(({ seq }) => seq === 1)?.step : appliedVpc(run) ? 'apply' : undefined /* 구성 단계의 조건 충족 여부를 반환한다 */
} /* terraformOperation의 처리 범위를 닫는다 */

export function topologyForRun(expected?: ExpectedTopology, run?: TerraformRun) { /* 예상, 실행을 받아 구성 단계의 topologyForRun 작업을 처리한다 */
  if (!expected || !run || expected.stack_id !== run.stack_id) return undefined /* 예상 값이 있는지 확인한다 */
  const externalVpc = appliedVpc(run) /* appliedVpc 호출 결과를 externalVpc 값으로 사용한다 */
  if (run.source === 'dashboard' && run.status === 'succeeded' && run.result_revision) { /* run.source 값이 비교 기준과 일치하는지 확인한다 */
    return expected.source === 'terraform-state' && expected.revision === run.result_revision ? expected : undefined /* 구성 단계의 조건 충족 여부를 반환한다 */
  } /* topologyForRun의 처리 범위를 닫는다 */
  if (!externalVpc) return expected.revision === run.revision ? expected : undefined /* externalVpc 값이 있는지 확인한다 */
  return expected.source === 'terraform-state' && expected.resources.some(({ kind, enabled, aws_id }) => /* 구성 단계의 조건 충족 여부를 반환한다 */
    enabled && stageKinds.vpc.includes(kind) && aws_id === externalVpc) ? expected : undefined /* 구성 단계 값과 기대값을 비교한다 */
} /* topologyForRun의 처리 범위를 닫는다 */

function resourceStep(event: TerraformEvent): string | undefined { /* 이벤트를 받아 구성 단계의 resourceStep 작업을 처리한다 */
  const address = event.resource_address ?? '' /* 구성 단계의 주소를 정한다 */
  if (/\baws_nat_gateway\./.test(address)) return 'nat' /* 구성 단계 조건에 해당하면 여기서 결과를 반환한다 */
  if (/\baws_lb(?:_|\.)/.test(address)) return 'alb' /* 구성 단계 조건에 해당하면 여기서 결과를 반환한다 */
  if (/\baws_instance\./.test(address)) return 'ec2' /* 구성 단계 조건에 해당하면 여기서 결과를 반환한다 */
  if (/\b(?:aws_subnet|aws_route\w*)\./.test(address)) return 'subnet' /* 구성 단계 조건에 해당하면 여기서 결과를 반환한다 */
  if (/\b(?:aws_vpc|aws_internet_gateway)\./.test(address)) return 'vpc' /* 구성 단계 조건에 해당하면 여기서 결과를 반환한다 */
  return event.step /* event.step을 호출부에 반환한다 */
} /* resourceStep의 처리 범위를 닫는다 */

function routingReady(subnet: AwsSubnet) { /* 서브넷을 받아 구성 단계의 routingReady 작업을 처리한다 */
  const routes = subnet.default_routes ?? [] /* 구성 단계의 경로 목록을 정한다 */
  return subnet.state === 'available' && Boolean(subnet.route_table_id) /* 구성 단계의 조건 충족 여부를 반환한다 */
    && subnet.exposure !== 'unknown' && routes.every(({ state }) => state === 'active') /* subnet.exposure 조건도 함께 만족해야 한다 */
    && (subnet.exposure !== 'public' && !subnet.map_public_ip_on_launch /* subnet.exposure 조건도 함께 만족해야 한다 */
      || routes.some(({ target_type }) => target_type === 'internet_gateway')) /* 앞 조건이 거짓이면 이 조건도 검사한다 */
} /* routingReady의 처리 범위를 닫는다 */

function coversPlan(resources: ExpectedTopology['resources'], ready: Set<string>) { /* 리소스 목록, 준비 여부를 받아 구성 단계의 coversPlan 작업을 처리한다 */
  const named = new Set(resources.flatMap(({ aws_id }) => aws_id ? [aws_id] : [])) /* named 항목의 중복을 없앤다 */
  return [...named].every((id) => ready.has(id)) && ready.size >= named.size + resources.filter(({ aws_id }) => !aws_id).length /* 구성 단계 처리 결과를 호출부에 반환한다 */
} /* coversPlan의 처리 범위를 닫는다 */

export function applyProgress({ stackId, terraformOnly, inventory, traffic, run, expected, inventoryError, trafficError, topologyError, disconnected, requesting, /* 구성 단계에서 진행률을 적용한다 */
  now = Date.now() }: { /* 현재 시점을 now 값으로 기록한다 */
  stackId?: string; terraformOnly?: boolean; inventory?: AwsInventory; traffic?: TrafficSnapshot; run?: TerraformRun; expected?: ExpectedTopology /* 스택 ID 항목에 대응하는 값을 지정한다 */
  inventoryError?: boolean; trafficError?: boolean; topologyError?: boolean; disconnected?: boolean; requesting?: boolean; now?: number /* 인벤토리 오류 항목에 대응하는 값을 지정한다 */
}) { /* applyProgress의 처리 단계를 마친다 */
  const operation = terraformOperation(run) /* terraformOperation 호출 결과를 operation 값으로 사용한다 */
  const awaitingInventory = !requesting && operation === 'apply' && run?.status === 'succeeded' /* awaitingInventory 값을 결정할 조건을 비교한다 */
  if (terraformOnly) { /* terraformOnly 조건에 따라 구성 단계 처리를 나눈다 */
    // A standalone module may have no VPC. A different stack's run cannot confirm it.
    const completed = Boolean(awaitingInventory && !disconnected && stackId && run?.stack_id === stackId && run.result_revision) /* 완료 값을 결정할 조건을 비교한다 */
    return { operation, phases: new Map<TerraformStage, PhaseState>(), completed, hasTopology: false, /* 구성 단계 처리 결과를 호출부에 반환한다 */
      awaitingInventory: false, verification: completed ? 'confirmed' : undefined } as const /* awaitingInventory 항목에 대응하는 값을 지정한다 */
  } /* applyProgress의 처리 범위를 닫는다 */
  const finishedAt = terraformFinishedAt(run) /* terraformFinishedAt 호출 결과를 종료 시각 값으로 사용한다 */
  const scope = stackId ?? run?.stack_id ?? inventory?.stack_id /* 구성 단계의 범위를 정한다 */
  const inventoryObserved = Boolean(inventory && !inventoryError && (!scope || !inventory.stack_id || inventory.stack_id === scope)) /* 인벤토리 관측 값을 결정할 조건을 비교한다 */
  const freshInventory = inventoryObserved && Date.parse(inventory?.collected_at ?? '') >= finishedAt /* freshInventory 값을 결정할 조건을 비교한다 */
  const scopedTraffic = traffic && inventory?.vpc && traffic.vpc_id === inventory.vpc.id /* scopedTraffic 값을 결정할 조건을 비교한다 */
    && (!scope || !traffic.stack_id || traffic.stack_id === scope) ? traffic : undefined /* 범위 값이 있는지 확인한다 */
  const trafficObserved = Boolean(scopedTraffic && !trafficError) /* trafficObserved 값을 결정할 조건을 비교한다 */
  const freshTraffic = Boolean(scopedTraffic && !trafficError && Date.parse(scopedTraffic.collected_at) >= finishedAt) /* freshTraffic 값을 결정할 조건을 비교한다 */
  const plan = run ? topologyForRun(expected, run) /* 조건에 맞춰 계획을 선택한다 */
    : expected?.source === 'terraform-state' && expected.stack_id === scope ? expected : undefined /* 구성 단계 조건이 거짓일 때 사용할 값을 정한다 */
  const latest = new Map<string, TerraformEvent>() /* 최근 항목을 키별로 관리한다 */
  for (const event of requesting ? [] : run?.events ?? []) { /* 구성 단계에서 이벤트를 하나씩 처리한다 */
    const key = event.resource_address ?? event.step /* 구성 단계의 키를 정한다 */
    if (key && (latest.get(key)?.seq ?? 0) < event.seq) latest.set(key, event) /* 키 조건에 따라 구성 단계 처리를 나눈다 */
  } /* applyProgress의 처리 범위를 닫는다 */

  const vpc = inventory?.vpc /* 구성 단계의 VPC를 정한다 */
  const externalVpc = appliedVpc(run) /* appliedVpc 호출 결과를 externalVpc 값으로 사용한다 */
  const expectedVpcIds = plan?.resources.filter(({ kind, enabled, aws_id }) => enabled && aws_id && stageKinds.vpc.includes(kind)) /* 예상 VPC ID 목록 조건에 맞는 항목만 남긴다 */
  const sameVpc = (!externalVpc || vpc?.id === externalVpc) /* sameVpc 값을 결정할 조건을 비교한다 */
    && (!expectedVpcIds?.length || expectedVpcIds.some(({ aws_id }) => aws_id === vpc?.id)) /* 예상 VPC ID 목록 조건도 함께 만족해야 한다 */
  const subnets = inventory?.subnets ?? [] /* 구성 단계의 subnets을 정한다 */
  const routeTables = inventory?.route_tables ?? [] /* 구성 단계의 routeTables을 정한다 */
  const nats = inventory?.nat_gateways ?? [] /* 구성 단계의 nats을 정한다 */
  const instances = new Set(inventory?.instances.filter(({ state }) => presentInstanceStates.has(state)).map(({ id }) => id)) /* 인스턴스 목록 항목의 중복을 없앤다 */
  const edges = scopedTraffic?.edges ?? [] /* 구성 단계의 edges을 정한다 */
  const resourceIds = new Map(plan?.resources.map(({ key, aws_id }) => [key, aws_id] as const)) /* 리소스 ID 목록 항목을 키별로 관리한다 */
  const routeBySubnet = new Map(subnets.map(({ id, route_table_id }) => [id, route_table_id])) /* routeBySubnet 항목을 키별로 관리한다 */
  const routingMatches = (plan?.links ?? []).filter(({ kind }) => kind === 'subnet_route_table').every(({ from_key, to_key }) => { /* routingMatches 조건에 맞는 항목만 남긴다 */
    const subnet = resourceIds.get(from_key) /* get 호출 결과를 서브넷 값으로 사용한다 */
    const table = resourceIds.get(to_key) /* get 호출 결과를 표 값으로 사용한다 */
    return Boolean(subnet && table && routeBySubnet.get(subnet) === table) /* Boolean 호출 결과를 반환한다 */
  }) /* applyProgress의 처리 범위를 닫는다 */
  const expectedEdges = new Set(plan?.resources.flatMap(({ kind, enabled, aws_id }) => /* expectedEdges 항목의 중복을 없앤다 */
    enabled && aws_id && albEdgeKinds.has(kind) ? [aws_id] : [])) /* 사용 여부를 applyProgress 처리에 사용한다 */
  const activeEdges = edges.filter(({ arn, state }) => (state === 'active' || state === 'active_impaired') /* activeEdges 조건에 맞는 항목만 남긴다 */
    && (!expectedEdges.size || expectedEdges.has(arn))) /* expectedEdges.size 조건도 함께 만족해야 한다 */
  const activeGroups = new Map(activeEdges.flatMap(({ groups }) => groups.map((group) => [group.arn, group] as const))) /* 활성 그룹 목록 항목을 키별로 관리한다 */
  // This AWS response includes registration IDs as well as health. Verify membership independently of health.
  const registrations = new Map(scopedTraffic?.health.map(({ group_arn, targets }) => [group_arn, targets] as const)) /* registrations 항목을 키별로 관리한다 */
  const registrationsMatch = (plan?.links ?? []).filter(({ kind }) => kind === 'alb_target_registration').every(({ from_key, to_key }) => { /* registrationsMatch 조건에 맞는 항목만 남긴다 */
    const groupId = resourceIds.get(from_key) /* get 호출 결과를 그룹 ID 값으로 사용한다 */
    const instanceId = resourceIds.get(to_key) /* get 호출 결과를 인스턴스 ID 값으로 사용한다 */
    const group = groupId && activeGroups.get(groupId) /* 그룹 값을 결정할 조건을 비교한다 */
    if (!group || !instanceId) return false /* 그룹 조건에 해당하면 여기서 결과를 반환한다 */
    return registrations.get(group.arn)?.some((target) => target.reason !== 'Target.NotRegistered' /* get 호출 결과를 반환한다 */
      && (target.node_id === instanceId || (group.target_type === 'instance' && target.id === instanceId && instances.has(instanceId)))) ?? false /* target.node_id 조건도 함께 만족해야 한다 */
  }) /* applyProgress의 처리 범위를 닫는다 */
  const observations: Record<TerraformStage, { total: number; ready: Set<string>; complete: boolean; absent?: boolean }> = { /* 구성 단계의 관측 목록을 정한다 */
    vpc: { total: Number(Boolean(vpc)), ready: new Set(vpc?.state === 'available' ? [vpc.id] : []), complete: vpc?.state === 'available' }, /* VPC 항목에 대응하는 값을 지정한다 */
    subnet: { /* 서브넷 항목에 대응하는 값을 지정한다 */
      total: subnets.length, /* 합계 항목에 대응하는 값을 지정한다 */
      ready: new Set([...subnets.filter(routingReady).map(({ id }) => id), /* 준비 여부 항목에 대응하는 값을 지정한다 */
        ...routeTables.filter(({ default_routes }) => default_routes.every(({ state }) => state === 'active')).map(({ id }) => id)]), /* 구성 단계에서 filter을 호출한다 */
      complete: subnets.length > 0 && subnets.every(routingReady) && routingMatches, /* complete 항목에 대응하는 값을 지정한다 */
    }, /* applyProgress의 처리 범위를 닫는다 */
    nat: { total: nats.length, ready: new Set(nats.filter(({ state }) => state === 'available').map(({ id }) => id)), /* nat 항목에 대응하는 값을 지정한다 */
      complete: nats.length > 0 && nats.every(({ state }) => state === 'available'), /* complete 항목에 대응하는 값을 지정한다 */
      absent: inventory?.gateway_status?.nat_gateways === 'observed' && !nats.length }, /* absent 항목에 대응하는 값을 지정한다 */
    ec2: { total: instances.size, ready: instances, complete: instances.size > 0 }, /* EC2 항목에 대응하는 값을 지정한다 */
    alb: { /* ALB 항목에 대응하는 값을 지정한다 */
      total: edges.length, /* 합계 항목에 대응하는 값을 지정한다 */
      ready: new Set([...activeEdges.map(({ arn }) => arn), ...[...activeGroups.keys()].filter((arn) => registrations.has(arn))]), /* 준비 여부 항목에 대응하는 값을 지정한다 */
      complete: activeEdges.length > 0 && activeEdges.length === (expectedEdges.size || edges.length) /* complete 항목에 대응하는 값을 지정한다 */
        && [...activeGroups.keys()].every((arn) => registrations.has(arn)), /* 구성 단계 조건도 함께 만족해야 한다 */
      absent: Boolean(scopedTraffic && !edges.length), /* absent 항목에 대응하는 값을 지정한다 */
    }, /* applyProgress의 처리 범위를 닫는다 */
  } /* applyProgress의 처리 범위를 닫는다 */

  const phases = new Map<TerraformStage, PhaseState>() /* phases 항목을 키별로 관리한다 */
  for (const id of Object.keys(stageKinds) as TerraformStage[]) { /* 구성 단계에서 ID를 하나씩 처리한다 */
    const events = [...latest.values()].filter((event) => resourceStep(event) === id) /* 이벤트 목록 조건에 맞는 항목만 남긴다 */
    const desired = plan?.resources.filter(({ kind }) => stageKinds[id].includes(kind)) ?? [] /* desired 조건에 맞는 항목만 남긴다 */
    const enabled = desired.filter(({ enabled }) => enabled) /* 사용 여부 조건에 맞는 항목만 남긴다 */
    const observed = observations[id] /* 지정한 위치에서 관측을 읽는다 */
    const fresh = id === 'alb' ? freshTraffic : freshInventory /* fresh 값을 결정할 조건을 비교한다 */
    const observable = id === 'alb' ? trafficObserved : inventoryObserved /* observable 값을 결정할 조건을 비교한다 */
    const namedResources = enabled.length > 0 && enabled.every(({ aws_id }) => Boolean(aws_id)) /* namedResources 값을 결정할 조건을 비교한다 */
    const confirmed = (namedResources || observed.complete) && coversPlan(enabled, observed.ready) /* confirmed 값을 결정할 조건을 비교한다 */
      && (id !== 'subnet' || routingMatches) && (id !== 'alb' || registrationsMatch) /* ID 조건도 함께 만족해야 한다 */
    const optionalInState = plan?.source === 'terraform-state' && (id === 'nat' || id === 'alb') /* optionalInState 값을 결정할 조건을 비교한다 */

    let state: PhaseState = 'waiting' /* 구성 단계의 상태를 정한다 */
    if (events.some(({ status }) => status === 'failed')) state = 'failed' /* events.some 값이 비교 기준과 일치하는지 확인한다 */
    else if (!enabled.length && (optionalInState || desired.length > 0 || events.length > 0 && events.every(({ status }) => status === 'skipped'))) state = 'skipped' /* enabled.length 값이 비교 기준과 일치하는지 확인한다 */
    else if (!requesting && confirmed && observable && sameVpc /* requesting 조건이 성립하지 않는 경우를 처리한다 */
      && (awaitingInventory ? fresh : namedResources /* awaitingInventory 조건도 함께 만족해야 한다 */
        || !run && (id === 'vpc' || observed.complete) /* 앞 조건이 거짓이면 이 조건도 검사한다 */
        || run?.source !== 'dashboard' && events.some(({ status }) => status === 'succeeded') /* 앞 조건이 거짓이면 이 조건도 검사한다 */
          && events.every(({ status }) => status === 'succeeded' || status === 'skipped'))) state = 'ready' /* events.every 조건도 함께 만족해야 한다 */
    else if ((awaitingInventory && fresh && sameVpc || !run && !requesting && observable) && observed.absent && !enabled.length && !events.length) state = 'skipped' /* awaitingInventory 조건에 따라 구성 단계 처리를 나눈다 */
    else if (observed.total || awaitingInventory || events.some(({ status }) => status === 'running' || status === 'succeeded')) state = 'checking' /* observed.total 값이 비교 기준과 일치하는지 확인한다 */
    phases.set(id, state) /* phases을 저장한다 */
  } /* applyProgress의 처리 범위를 닫는다 */
  const hasTopology = Boolean(plan?.resources.some(({ kind, enabled }) => enabled && stageKinds.vpc.includes(kind))) /* hasTopology 조건을 만족하는 항목을 찾는다 */
  const completed = awaitingInventory && hasTopology && freshInventory && Boolean(vpc) && !disconnected && !topologyError /* 완료 값을 결정할 조건을 비교한다 */
    && [...phases.values()].every((state) => state === 'ready' || state === 'skipped') /* 준비 여부 조건도 함께 만족해야 한다 */
  const needsTraffic = plan?.source !== 'terraform-state' /* needsTraffic 값을 결정할 조건을 비교한다 */
    || plan.resources.some(({ kind, enabled }) => enabled && stageKinds.alb.includes(kind)) /* 앞 조건이 거짓이면 이 조건도 검사한다 */
  const verification = !awaitingInventory ? undefined : completed ? 'confirmed' /* 조건에 맞춰 검증을 선택한다 */
    : inventoryError || topologyError || (needsTraffic && trafficError) ? 'unavailable' /* 구성 단계 조건이 거짓일 때 사용할 값을 정한다 */
    : !Number.isFinite(finishedAt) || now >= finishedAt + terraformVerificationWindow ? 'delayed' : 'waiting' /* 구성 단계 조건이 거짓일 때 사용할 값을 정한다 */
  return { operation, phases, completed, hasTopology, awaitingInventory: awaitingInventory && !completed, verification } as const /* 구성 단계 처리 결과를 호출부에 반환한다 */
} /* applyProgress의 처리 범위를 닫는다 */

export type TerraformProgressState = ReturnType<typeof applyProgress> /* 구성 단계에서 사용할 TerraformProgressState 타입을 정의한다 */
