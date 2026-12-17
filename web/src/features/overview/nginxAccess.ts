import type { ExpectedTopology } from '../terraform/terraformProgressState' /* 접속 가능 여부를 확인할 때 쓰는 기대 구성 타입을 가져온다 */
import type { TrafficSnapshot } from '../../observations/trafficData' /* 공개 ALB와 대상 그룹의 관측 형식을 참조한다 */

// Only open an HTTPS origin. The address is never a URL supplied by the browser.
function httpsOrigin(value: unknown) { /* 접속 주소의 프로토콜과 공개 호스트 형식을 검사한다 */
  if (typeof value !== 'string' || value.length > 266 || /* 문자열이 아니거나 URL 길이 제한을 넘으면 제외한다 */
    !/^https:\/\/(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?::443)?\/?$/i.test(value)) return /* 경로와 인증 정보를 제외하고 도메인과 기본 HTTPS 포트만 허용한다 */
  try { /* 브라우저의 URL 변환이 실패해도 상세 창을 유지한다 */
    const { hostname, origin } = new URL(value) /* 호스트와 포트를 표준 URL 형식으로 정리한다 */
    if (hostname.length <= 253 && !/\.(localhost|local|internal|lab|invalid)$/.test(hostname)) return origin /* 긴 호스트 이름과 로컬 전용 접미사를 걸러낸다 */
  } catch { /* 도메인 파싱 실패를 접속 정보 없음으로 처리한다 */
    // Invalid IDN labels must not interrupt detail rendering.
    return /* 유효한 링크를 만들 수 없으면 주소를 반환하지 않는다 */
  } /* 잘못된 URL 처리를 마친다 */
} /* 접속 주소 검사를 마친다 */

export function nginxAccess(stackId: string | undefined, vpcId: string, nodeId: string, /* 선택한 노드에 연결된 HTTPS 접속 주소를 확인한다 */
  topology?: ExpectedTopology, traffic?: TrafficSnapshot) { /* 기대 구성과 실제 ALB 관측을 함께 받는다 */
  if (!traffic || traffic.vpc_id !== vpcId || (traffic.stack_id ?? undefined) !== stackId) return /* 다른 스택이나 VPC의 관측 결과를 재사용하지 않는다 */
  const access = topology?.nginx_access?.[nodeId] /* 선택한 EC2 ID로 연결 정보를 찾는다 */
  if (topology && topology.stack_id !== stackId) return /* 스택을 바꾼 직후 남은 이전 구성은 제외한다 */
  if (!access && Object.keys(topology?.nginx_access ?? {}).length) return /* 개별 연결 정보가 있는 구성은 미등록 노드에 공통 주소를 제공하지 않는다 */
  if (access) { /* 서버별 접속 정보가 있으면 실제 공개 경로와 대조한다 */
    if (topology?.source !== 'terraform-state' || access.vpc_id !== vpcId || !access.edge_arn || !access.group_arn) return /* Terraform 상태에서 확인된 VPC와 ALB 및 그룹 식별자가 필요하다 */
    const edge = traffic.edges.find(({ arn }) => arn === access.edge_arn) /* 출력에 기록된 ARN으로 실제 ALB를 찾는다 */
    if (!edge || edge.scheme !== 'internet-facing' || !edge.groups?.some(group => group.arn === access.group_arn)) return /* 인터넷에 공개된 ALB와 연결된 그룹만 허용한다 */
    const route = edge.listeners?.some(listener => listener.protocol === 'HTTPS' && listener.port === 443 && /* 443 포트에 HTTPS 리스너가 있는지 검사한다 */
      listener.routes?.some(rule => rule.default && rule.forward?.some(target => /* 리스너의 기본 전달 규칙에서 대상 그룹을 찾는다 */
        target.group_arn === access.group_arn && target.weight !== 0))) /* 가중치가 0인 대상 그룹은 연결에서 제외한다 */
    if (route && traffic.health.some(group => group.group_arn === access.group_arn && /* 같은 대상 그룹의 현재 등록 목록을 확인한다 */
      group.targets?.some(target => target.node_id === nodeId))) return httpsOrigin(access.url) /* 선택한 서버가 등록돼 있으면 검증을 거친 주소를 반환한다 */
    return /* 연결을 확인할 수 없으면 접속 버튼을 숨긴다 */
  } /* 서버별 연결 정보 검증을 마친다 */

  // Stacks with a configured probe can supply an observed origin without Terraform outputs.
  const probe = traffic.probes?.find(item => item.path === '/healthz' && item.outcome === 'observed' && item.status_code === 200) /* 관측된 Web 상태 검사 중 응답 코드가 200인 결과만 고른다 */
  if (!probe?.edge_arn) return /* 어떤 ALB가 응답했는지 식별할 수 없으면 중단한다 */
  const edge = traffic.edges.find(item => item.arn === probe.edge_arn) /* 응답 검사에 사용한 ALB를 찾는다 */
  if (!edge || edge.scheme !== 'internet-facing') return /* 내부망 전용 ALB에는 외부 접속 버튼을 표시하지 않는다 */
  if (traffic.health.some(group => edge.groups?.some(item => item.arn === group.group_arn) && /* 관측한 ALB 소속의 대상 그룹인지 확인한다 */
    group.targets?.some(target => target.node_id === nodeId))) return httpsOrigin(traffic.example_origin) /* 선택한 서버가 등록된 경우에만 공개 주소를 반환한다 */
} /* 관측값을 이용한 접속 주소 선택을 마친다 */

export function folderNginxAccess(stackId?: string, topology?: ExpectedTopology) { /* 일반 Terraform 출력에서 선택한 EC2에 해당하는 주소만 고른다 */
  if (!stackId || topology?.source !== 'terraform-state' || topology.stack_id !== stackId || !topology.nginx_access) return [] /* 현재 스택의 Terraform 상태에서 읽은 연결 정보만 사용한다 */
  return topology.resources.flatMap(resource => { /* 링크가 없는 리소스는 결과 목록에서 제외한다 */
    const id = resource.aws_id /* 서버 이름이 달라져도 AWS ID로 연결한다 */
    if (!resource.enabled || resource.kind !== 'aws_instance' || !id) return [] /* 활성화된 EC2 이외의 리소스는 건너뛴다 */
    const url = httpsOrigin(topology.nginx_access?.[id]?.url) /* 해당 EC2의 HTTPS 출처를 검증한다 */
    return url ? [{ id, url }] : [] /* 주소 검증을 통과한 서버와 URL을 한 쌍으로 등록한다 */
  }) /* 각 리소스의 검사 결과를 한 목록으로 합친다 */
} /* 일반 스택의 접속 링크 생성을 마친다 */
