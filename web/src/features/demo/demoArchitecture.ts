import type { AwsInstance, AwsInventory, AwsSubnet } from '../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import type { DemoEnvironment, ServerNode } from './demo' /* demo에서 타입 정보만 가져온다 */
import type { TrafficSnapshot } from '../../observations/trafficData' /* trafficData에서 타입 정보만 가져온다 */

export function demoNode(node: ServerNode, subnetId: string | null, zone: string | null): AwsInstance { /* 노드, 서브넷 ID를 받아 시연 구성도의 demoNode 작업을 처리한다 */
  return { id: node.id, name: node.name ?? node.id, subnet_id: subnetId, availability_zone: zone, private_ip: null, /* 시연 구성도 처리 결과를 호출부에 반환한다 */
    instance_type: zone ? 'EC2 (데모)' : 'VMware', state: 'running', /* 인스턴스 자료형 항목에 대응하는 값을 지정한다 */
    role: node.layer === 'db' && node.standby ? 'db_restore' : node.layer === 'lab' ? 'db' : node.layer } /* 역할 항목에 대응하는 값을 지정한다 */
} /* demoNode의 처리 범위를 닫는다 */

export function demoArchitecture(data: DemoEnvironment, step: number | null, down: ReadonlySet<string>) { /* 데이터, 단계를 받아 시연 구성도의 demoArchitecture 작업을 처리한다 */
  const { cloud } = data /* 시연 구성도의 cloud를 정한다 */
  const local = data.nodes.filter(({ location }) => location === data.local.id).map((node) => demoNode(node, null, null)) /* 로컬 조건에 맞는 항목만 남긴다 */
  const at = new Date().toISOString() /* 시연 구성도의 시각을 정한다 */
  const scope = 'demo-aws' /* 시연 구성도의 범위를 정한다 */
  const gateway = 'igw-demo' /* 시연 구성도의 gateway를 정한다 */
  const alb = 'alb-demo' /* 시연 구성도의 ALB를 정한다 */
  const vpcId = 'vpc-demo' /* 시연 구성도의 VPC ID를 정한다 */
  const subnets: AwsSubnet[] = step != null && step >= 1 ? cloud.zones.flatMap(({ name, id }, index) => /* subnets 값을 결정할 조건을 비교한다 */
    ['public', 'app', 'db'].map((tier, row) => { /* 시연 구성도에서 사용할 콜백의 입력과 동작을 지정한다 */
      const target = tier === 'public' ? gateway : 'nat-demo-' + id.toLowerCase() /* 대상 값을 결정할 조건을 비교한다 */
      const useRoute = tier === 'public' || step >= 3 /* useRoute 값을 결정할 조건을 비교한다 */
      // The seed describes subnet roles. These subnet addresses are only used by the deployment demonstration.
      const network = cloud.cidr.split('.').slice(0, 2).join('.') /* split 호출 결과를 네트워크 값으로 사용한다 */
      return { id: 'subnet-demo-' + tier + '-' + id, name: 'demo-' + tier + '-' + id.toLowerCase(), availability_zone: name, /* 시연 구성도 처리 결과를 호출부에 반환한다 */
        state: step === 1 ? 'pending' : 'available', cidrs: [network + '.' + (1 + row * 10 + index) + '.0/24'], /* 상태 항목에 대응하는 값을 지정한다 */
        exposure: tier === 'public' ? 'public' : 'private', route_table_id: 'rtb-demo-' + (tier === 'public' ? 'public' : id.toLowerCase()), /* exposure 항목에 대응하는 값을 지정한다 */
        default_routes: useRoute ? [{ destination: '0.0.0.0/0', target_id: target, target_type: tier === 'public' ? 'internet_gateway' : 'nat_gateway', state: 'active' }] : [], /* 기본 경로 목록 항목에 대응하는 값을 지정한다 */
        map_public_ip_on_launch: false } /* map_public_ip_on_launch 항목에 대응하는 값을 지정한다 */
    })) : [] /* demoArchitecture의 처리 단계를 마친다 */
  const aws = step != null && step >= 3 ? data.nodes.flatMap((node) => { /* AWS 값을 결정할 조건을 비교한다 */
    const zone = cloud.zones.find(({ id }) => id === node.location) /* 영역 조건을 만족하는 항목을 찾는다 */
    if (!zone) return [] /* 영역 조건에 해당하면 여기서 결과를 반환한다 */
    const instance = demoNode(node, 'subnet-demo-' + (node.layer === 'db' ? 'db' : 'app') + '-' + zone.id, zone.name) /* 인스턴스 값을 결정할 조건을 비교한다 */
    return [{ ...instance, state: step === 3 ? 'pending' : 'running' }] /* 시연 구성도의 조건 충족 여부를 반환한다 */
  }) : [] /* demoArchitecture의 처리 단계를 마친다 */
  const inventory: AwsInventory = { /* 시연 구성도의 인벤토리를 정한다 */
    source: 'aws', region: cloud.region, project: scope, collected_at: at, stack_id: scope, /* 원본 항목에 대응하는 값을 지정한다 */
    vpc: step == null ? null : { id: vpcId, name: 'albatross-demo-vpc', cidrs: [cloud.cidr], state: step === 0 ? 'pending' : 'available' }, /* VPC 항목에 대응하는 값을 지정한다 */
    subnets, instances: aws, /* subnets을 관련 항목에 포함한다 */
    internet_gateways: step != null && step > 0 ? [{ id: gateway, name: 'demo-igw', state: 'attached' }] : [], /* internet_gateways 값을 결정할 조건을 비교한다 */
    nat_gateways: step != null && step >= 2 ? cloud.zones.map(({ id }) => ({ /* 각 항목을 변환해 nat_gateways을 만든다 */
      id: 'nat-demo-' + id.toLowerCase(), subnet_id: 'subnet-demo-public-' + id, /* ID 항목에 대응하는 값을 지정한다 */
      name: 'demo-nat-' + id.toLowerCase(), state: step === 2 ? 'pending' : 'available', connectivity_type: 'public', /* 이름 항목에 대응하는 값을 지정한다 */
    })) : [], /* demoArchitecture의 처리 단계를 마친다 */
    database_route: step != null && step >= 4 ? { /* 데이터베이스 경로 값을 결정할 조건을 비교한다 */
      endpoint: cloud.databaseRoute.endpoint, port: 5432, target_id: cloud.databaseRoute.primaryNodeId, /* 엔드포인트 항목에 대응하는 값을 지정한다 */
    } : null, /* demoArchitecture의 처리 단계를 마친다 */
  } /* demoArchitecture의 처리 범위를 닫는다 */

  const traffic: TrafficSnapshot | undefined = step != null && step >= 4 ? { /* traffic 값을 결정할 조건을 비교한다 */
    source: 'aws-elbv2', vpc_id: vpcId, collected_at: at, probes: [], probe_error: null, /* 원본 항목에 대응하는 값을 지정한다 */
    edges: [{ arn: alb, name: cloud.ingress.name, scheme: 'internet-facing', state: step === 4 ? 'provisioning' : 'active', /* edges 항목에 대응하는 값을 지정한다 */
      subnet_ids: subnets.filter(({ exposure }) => exposure === 'public').map(({ id }) => id), /* 서브넷 ID 목록 항목에 대응하는 값을 지정한다 */
      listeners: [{ protocol: 'HTTPS', port: 443, routes: cloud.ingress.routes.map(({ path, layer }) => ({ /* listeners 항목에 대응하는 값을 지정한다 */
        id: layer, paths: [path], hosts: [], other_conditions: [], default: path === '/', forward: [{ group_arn: layer, weight: null }], /* ID 항목에 대응하는 값을 지정한다 */
      })) }], /* demoArchitecture의 처리 범위를 닫는다 */
      groups: cloud.ingress.routes.map(({ layer, service }) => ({ arn: layer, name: service, port: layer === 'web' ? 80 : 8000, target_type: 'instance' })), /* 그룹 목록 항목에 대응하는 값을 지정한다 */
    }], /* demoArchitecture의 처리 범위를 닫는다 */
    health: cloud.ingress.routes.map(({ layer }) => ({ group_arn: layer, /* 상태 검사 항목에 대응하는 값을 지정한다 */
      targets: aws.filter(({ role }) => role === layer).map((node) => ({ id: node.id, port: null, node_id: node.id, zone: node.availability_zone, /* 대상 목록 항목에 대응하는 값을 지정한다 */
        state: down.has(node.id) ? 'unhealthy' : 'healthy' })), /* 상태 항목에 대응하는 값을 지정한다 */
    })), /* demoArchitecture의 처리 범위를 닫는다 */
  } : undefined /* demoArchitecture의 처리 단계를 마친다 */

  return { inventory, local, traffic } /* 시연 구성도 처리 결과를 호출부에 반환한다 */
} /* demoArchitecture의 처리 범위를 닫는다 */
