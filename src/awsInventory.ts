export type AwsSubnet = {
  id: string
  name: string | null
  availability_zone: string
  state: string
  cidrs: string[]
  exposure: 'public' | 'private' | 'unknown'
}

export type AwsInstance = {
  id: string
  name: string | null
  subnet_id: string | null
  availability_zone: string | null
  instance_type: string
  private_ip: string | null
  state: string
  role?: string | null
}

export type AwsInventory = {
  source: 'aws'
  region: string
  project: string
  collected_at: string
  vpc: { id: string; name: string | null; cidrs: string[]; state: string } | null
  subnets: AwsSubnet[]
  instances: AwsInstance[]
}

export async function fetchAwsInventory(signal: AbortSignal): Promise<AwsInventory> {
  const response = await fetch('/api/inventory/aws', { signal, cache: 'no-store' }).catch(() => {
    throw new Error('관리 API에 연결하지 못했습니다.')
  })
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const message = payload?.detail?.message
    throw new Error(typeof message === 'string' ? message : '관리 API에서 AWS 인벤토리를 가져오지 못했습니다.')
  }

  const inventory = payload as AwsInventory | null
  if (
    inventory?.source !== 'aws' || typeof inventory.region !== 'string' || typeof inventory.project !== 'string' ||
    !Number.isFinite(Date.parse(inventory.collected_at)) || (inventory.vpc !== null && typeof inventory.vpc?.id !== 'string') ||
    !Array.isArray(inventory.subnets) || !Array.isArray(inventory.instances)
  ) {
    throw new Error('관리 API의 운영 인벤토리 응답을 확인하세요.')
  }
  return inventory
}
