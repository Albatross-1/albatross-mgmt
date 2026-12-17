import type { AwsInventory } from '../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import type { ServiceObservation } from '../../observations/serviceHealth' /* serviceHealth에서 타입 정보만 가져온다 */

type ObservedResource = { /* 구성 이력에서 사용할 ObservedResource 타입을 정의한다 */
  kind: 'vpc' | 'subnet' | 'instance' | 'service' /* 유형 항목에 대응하는 값을 지정한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  name: string /* 이름 항목에 대응하는 값을 지정한다 */
  state: string /* 상태 항목에 대응하는 값을 지정한다 */
  detail?: string | null /* 상세 정보 항목에 대응하는 값을 지정한다 */
} /* ObservedResource의 처리 범위를 닫는다 */

export type ProvisioningEvent = ObservedResource & { key: string; at: number } /* 구성 이력에서 사용할 ProvisioningEvent 타입을 정의한다 */
type Timeline = { /* 구성 이력에서 사용할 Timeline 타입을 정의한다 */
  scope: string /* 범위 항목에 대응하는 값을 지정한다 */
  inventoryAt: number /* 인벤토리 시각 항목에 대응하는 값을 지정한다 */
  serviceAt: number /* 서비스 시각 항목에 대응하는 값을 지정한다 */
  observed: Map<string, string> /* 관측 항목에 대응하는 값을 지정한다 */
  events: ProvisioningEvent[] /* 이벤트 목록 항목에 대응하는 값을 지정한다 */
} /* Timeline의 처리 범위를 닫는다 */

export const provisioningPollInterval = 5_000 /* 구성 이력의 provisioningPollInterval을 정한다 */
export const emptyProvisioningTimeline: Timeline = { /* 구성 이력의 emptyProvisioningTimeline를 정한다 */
  scope: '', inventoryAt: -Infinity, serviceAt: -Infinity, observed: new Map(), events: [], /* 범위 항목에 대응하는 값을 지정한다 */
} /* 구성 이력의 처리 범위를 닫는다 */

export function needsProvisioningWatch({ vpc, subnets, instances }: AwsInventory) { /* 구성 이력에서 provisioning_watch 조건을 확인한다 */
  return vpc?.state !== 'available' || subnets.length === 0 || instances.length === 0 /* 구성 이력의 조건 충족 여부를 반환한다 */
    || subnets.some(({ state }) => state === 'pending') /* 앞 조건이 거짓이면 이 조건도 검사한다 */
    || instances.some(({ state }) => state === 'pending') /* 앞 조건이 거짓이면 이 조건도 검사한다 */
} /* needsProvisioningWatch의 처리 범위를 닫는다 */

export function observeProvisioning( /* 구성 이력에서 provisioning을 관측한다 */
  previous: Timeline, /* 이전 항목에 대응하는 값을 지정한다 */
  inventory: AwsInventory, /* 인벤토리 항목에 대응하는 값을 지정한다 */
  services: ReadonlyMap<string, ServiceObservation[]>, /* 서비스 목록 항목에 대응하는 값을 지정한다 */
  healthAt?: number, /* 상태 검사 시각 항목에 대응하는 값을 지정한다 */
): Timeline { /* observeProvisioning 본문에서 앞서 받은 입력을 사용한다 */
  const { vpc, subnets, instances } = inventory /* 구성 이력의 VPC를 정한다 */
  const inventoryAt = Date.parse(inventory.collected_at) /* parse 호출 결과를 인벤토리 시각 값으로 사용한다 */
  if (!Number.isFinite(inventoryAt) || inventoryAt < previous.inventoryAt) return previous /* Number.isFinite 조건에 해당하면 여기서 결과를 반환한다 */
  const scope = JSON.stringify([inventory.region, inventory.project, vpc?.id]) /* stringify 호출 결과를 범위 값으로 사용한다 */
  const prior = previous.scope === scope ? previous : emptyProvisioningTimeline /* prior 값을 결정할 조건을 비교한다 */
  const observed = new Map(prior.observed) /* 관측 항목을 키별로 관리한다 */
  const events = [...prior.events] /* 구성 이력의 이벤트 목록을 정한다 */
  let serviceAt = prior.serviceAt /* 구성 이력의 서비스 시각을 정한다 */

  function note(resource: ObservedResource, at: number) { /* 리소스, 시각을 받아 구성 이력의 note 작업을 처리한다 */
    const key = JSON.stringify([resource.kind, resource.id]) /* stringify 호출 결과를 키 값으로 사용한다 */
    if (observed.get(key) === resource.state) return /* observed.get 값이 비교 기준과 일치하는지 확인한다 */
    observed.set(key, resource.state) /* 관측을 저장한다 */
    events.push({ ...resource, at, key: JSON.stringify([key, at, resource.state]) }) /* 이벤트 목록에 항목을 추가한다 */
  } /* note의 처리 범위를 닫는다 */

  if (vpc && inventoryAt > prior.inventoryAt) { /* VPC 조건에 따라 구성 이력 처리를 나눈다 */
    note({ kind: 'vpc', id: vpc.id, name: vpc.name ?? vpc.id, state: vpc.state }, inventoryAt) /* 구성 이력에서 note를 호출한다 */
    for (const { id, name, state, availability_zone: detail } of subnets) { /* 구성 이력에서 { id, name, state, availability_zone: detail }를 하나씩 처리한다 */
      note({ kind: 'subnet', id, name: name ?? id, state, detail }, inventoryAt) /* 구성 이력에서 note를 호출한다 */
    } /* observeProvisioning의 처리 범위를 닫는다 */
    for (const { id, name, state, availability_zone: detail } of instances) { /* 구성 이력에서 { id, name, state, availability_zone: detail }를 하나씩 처리한다 */
      note({ kind: 'instance', id, name: name ?? id, state, detail }, inventoryAt) /* 구성 이력에서 note를 호출한다 */
    } /* observeProvisioning의 처리 범위를 닫는다 */
  } /* observeProvisioning의 처리 범위를 닫는다 */

  if (vpc && healthAt !== undefined && Number.isFinite(healthAt) && healthAt >= serviceAt) { /* VPC 값이 있는지 확인한다 */
    serviceAt = healthAt /* 구성 이력의 서비스 시각을 정한다 */
    for (const instance of instances) { /* 구성 이력에서 인스턴스를 하나씩 처리한다 */
      if (instance.state !== 'running') continue /* instance.state 값이 비교 기준과 일치하는지 확인한다 */
      for (const service of services.get(instance.id) ?? []) { /* 구성 이력에서 서비스를 하나씩 처리한다 */
        if (service.kind === 'collector' || service.state !== 'healthy') continue /* service.kind 값이 비교 기준과 일치하는지 확인한다 */
        note({ /* 구성 이력에서 note를 호출한다 */
          kind: 'service', id: JSON.stringify([instance.id, service.name]), /* 유형 항목에 대응하는 값을 지정한다 */
          name: instance.name ?? instance.id, state: service.state, detail: service.name, /* 이름 항목에 대응하는 값을 지정한다 */
        }, healthAt) /* observeProvisioning의 처리 단계를 마친다 */
      } /* observeProvisioning의 처리 범위를 닫는다 */
    } /* observeProvisioning의 처리 범위를 닫는다 */
  } /* observeProvisioning의 처리 범위를 닫는다 */

  return { scope, inventoryAt, serviceAt, observed, events: events.sort((a, b) => a.at - b.at).slice(-8) } /* 구성 이력 처리 결과를 호출부에 반환한다 */
} /* observeProvisioning의 처리 범위를 닫는다 */
