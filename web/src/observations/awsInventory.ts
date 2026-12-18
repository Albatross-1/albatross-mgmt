import type { MonitoringIntervals } from '../features/monitoring/monitoringIntervals.ts'
import { requestJson } from '../api/client.ts' /* AWS 인벤토리에 필요한 client.ts 모듈을 불러온다 */
import { scopedApi } from '../features/stacks/stackScope' /* AWS 인벤토리에 필요한 stackScope 모듈을 불러온다 */
export type AwsRoute = { /* AWS 인벤토리에서 사용할 AwsRoute 타입을 정의한다 */
  destination: string /* destination 항목에 대응하는 값을 지정한다 */
  target_id: string | null /* 대상 ID 항목에 대응하는 값을 지정한다 */
  target_type: string | null /* 대상 자료형 항목에 대응하는 값을 지정한다 */
  state: string | null /* 상태 항목에 대응하는 값을 지정한다 */
} /* AwsRoute의 처리 범위를 닫는다 */

export type AwsSubnet = { /* AWS 인벤토리에서 사용할 AwsSubnet 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  name: string | null /* 이름 항목에 대응하는 값을 지정한다 */
  availability_zone: string /* 가용 영역 항목에 대응하는 값을 지정한다 */
  state: string /* 상태 항목에 대응하는 값을 지정한다 */
  cidrs: string[] /* cidrs 항목에 대응하는 값을 지정한다 */
  exposure: 'public' | 'private' | 'unknown' /* exposure 항목에 대응하는 값을 지정한다 */
  route_table_id?: string | null /* 경로 표 ID 항목에 대응하는 값을 지정한다 */
  default_routes?: AwsRoute[] /* 기본 경로 목록 항목에 대응하는 값을 지정한다 */
  map_public_ip_on_launch?: boolean | null /* map_public_ip_on_launch 항목에 대응하는 값을 지정한다 */
} /* AwsSubnet의 처리 범위를 닫는다 */

export type AwsInstance = { /* AWS 인벤토리에서 사용할 AwsInstance 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  name: string | null /* 이름 항목에 대응하는 값을 지정한다 */
  subnet_id: string | null /* 서브넷 ID 항목에 대응하는 값을 지정한다 */
  availability_zone: string | null /* 가용 영역 항목에 대응하는 값을 지정한다 */
  instance_type: string /* 인스턴스 자료형 항목에 대응하는 값을 지정한다 */
  private_ip: string | null /* 사설 IP 항목에 대응하는 값을 지정한다 */
  state: string /* 상태 항목에 대응하는 값을 지정한다 */
  role?: string | null /* 역할 항목에 대응하는 값을 지정한다 */
  aws_status_checks?: { status: 'observed' | 'unavailable' | 'permission_denied' | 'not_applicable'; system: string | null; instance: string | null } /* AWS 상태 검사 목록 항목에 대응하는 값을 지정한다 */
} /* AwsInstance의 처리 범위를 닫는다 */

export type AwsNatGateway = { id: string; name?: string | null; subnet_id: string | null; state: string; connectivity_type?: string | null; availability_mode?: string | null } /* AWS 인벤토리에서 사용할 AwsNatGateway 타입을 정의한다 */
export type AwsInternetGateway = { id: string; name?: string | null; state?: string | null } /* AWS 인벤토리에서 사용할 AwsInternetGateway 타입을 정의한다 */
export type AwsRouteTable = { id: string; default_routes: AwsRoute[] } /* AWS 인벤토리에서 사용할 AwsRouteTable 타입을 정의한다 */

export type AwsInventory = { /* AWS 인벤토리에서 사용할 AwsInventory 타입을 정의한다 */
  source: 'aws' /* 원본 항목에 대응하는 값을 지정한다 */
  region: string /* 리전 항목에 대응하는 값을 지정한다 */
  project: string /* 프로젝트 항목에 대응하는 값을 지정한다 */
  collected_at: string /* 수집 시각 항목에 대응하는 값을 지정한다 */
  vpc: { id: string; name: string | null; cidrs: string[]; state: string } | null /* VPC 항목에 대응하는 값을 지정한다 */
  subnets: AwsSubnet[] /* subnets 항목에 대응하는 값을 지정한다 */
  instances: AwsInstance[] /* 인스턴스 목록 항목에 대응하는 값을 지정한다 */
  monitoring_intervals?: MonitoringIntervals | null
  stack_id?: string | null /* 스택 ID 항목에 대응하는 값을 지정한다 */
  internet_gateways?: AwsInternetGateway[] /* internet_gateways 항목에 대응하는 값을 지정한다 */
  nat_gateways?: AwsNatGateway[] /* nat_gateways 항목에 대응하는 값을 지정한다 */
  route_tables?: AwsRouteTable[] /* route_tables 항목에 대응하는 값을 지정한다 */
  gateway_status?: Record<string, 'observed' | 'unavailable' | 'not_collected'> /* gateway_status 항목에 대응하는 값을 지정한다 */
  database_endpoint?: { hostname: string; port: number } | null /* 데이터베이스 엔드포인트 항목에 대응하는 값을 지정한다 */
  database_route?: { endpoint: string; port: number; target_id: string | null } | null /* 데이터베이스 경로 항목에 대응하는 값을 지정한다 */
} /* AwsInventory의 처리 범위를 닫는다 */

export async function fetchAwsInventory(signal: AbortSignal, stackId?: string): Promise<AwsInventory> { /* AWS 인벤토리에서 AWS 인벤토리를 조회한다 */
  const inventory = await requestJson<AwsInventory>(scopedApi('/api/inventory/aws', stackId), /* 비동기 작업을 마친 뒤 인벤토리를 받는다 */
    '관리 API에서 AWS 인벤토리를 가져오지 못했습니다.', { signal, networkError: '관리 API에 연결하지 못했습니다.' }) /* ‘관리’ 문구를 AWS 인벤토리에 포함한다 */
  if ( /* AWS 인벤토리 조건에 따라 AWS 인벤토리 처리를 나눈다 */
    inventory?.source !== 'aws' || typeof inventory.region !== 'string' || typeof inventory.project !== 'string' || /* 인벤토리를 fetchAwsInventory 처리에 사용한다 */
    !Number.isFinite(Date.parse(inventory.collected_at)) || (inventory.vpc !== null && typeof inventory.vpc?.id !== 'string') || /* Number을 fetchAwsInventory 처리에 사용한다 */
    !Array.isArray(inventory.subnets) || !Array.isArray(inventory.instances) /* Array를 fetchAwsInventory 처리에 사용한다 */
  ) { /* fetchAwsInventory 본문에서 앞서 받은 입력을 사용한다 */
    throw new Error('관리 API의 운영 인벤토리 응답을 확인하세요.') /* AWS 인벤토리 오류를 호출한 곳에 전달한다 */
  } /* fetchAwsInventory의 처리 범위를 닫는다 */
  return inventory /* 인벤토리를 호출부에 반환한다 */
} /* fetchAwsInventory의 처리 범위를 닫는다 */
