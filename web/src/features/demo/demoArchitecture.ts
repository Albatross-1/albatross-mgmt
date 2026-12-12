import type { AwsInstance, AwsInventory, AwsSubnet } from '../../observations/awsInventory'
import type { DemoEnvironment, ServerNode } from './demo'
import type { TrafficSnapshot } from '../../observations/trafficData'

export function demoNode(node: ServerNode, subnetId: string | null, zone: string | null): AwsInstance {
  return { id: node.id, name: node.name ?? node.id, subnet_id: subnetId, availability_zone: zone, private_ip: null,
    instance_type: zone ? 'EC2 (데모)' : 'VMware', state: 'running',
    role: node.layer === 'db' && node.standby ? 'db_restore' : node.layer === 'lab' ? 'db' : node.layer }
}

export function demoArchitecture(data: DemoEnvironment, step: number | null, down: ReadonlySet<string>) {
  const { cloud } = data
  const local = data.nodes.filter(({ location }) => location === data.local.id).map((node) => demoNode(node, null, null))
  const at = new Date().toISOString()
  const scope = 'demo-aws'
  const gateway = 'igw-demo'
  const alb = 'alb-demo'
  const vpcId = 'vpc-demo'
  const subnets: AwsSubnet[] = step != null && step >= 1 ? cloud.zones.flatMap(({ name, id }, index) =>
    ['public', 'app', 'db'].map((tier, row) => {
      const target = tier === 'public' ? gateway : 'nat-demo-' + id.toLowerCase()
      const useRoute = tier === 'public' || step >= 3
      // The seed describes subnet roles. These subnet addresses are only used by the deployment demonstration.
      const network = cloud.cidr.split('.').slice(0, 2).join('.')
      return { id: 'subnet-demo-' + tier + '-' + id, name: 'demo-' + tier + '-' + id.toLowerCase(), availability_zone: name,
        state: step === 1 ? 'pending' : 'available', cidrs: [network + '.' + (1 + row * 10 + index) + '.0/24'],
        exposure: tier === 'public' ? 'public' : 'private', route_table_id: 'rtb-demo-' + (tier === 'public' ? 'public' : id.toLowerCase()),
        default_routes: useRoute ? [{ destination: '0.0.0.0/0', target_id: target, target_type: tier === 'public' ? 'internet_gateway' : 'nat_gateway', state: 'active' }] : [],
        map_public_ip_on_launch: false }
    })) : []
  const aws = step != null && step >= 3 ? data.nodes.flatMap((node) => {
    const zone = cloud.zones.find(({ id }) => id === node.location)
    if (!zone) return []
    const instance = demoNode(node, 'subnet-demo-' + (node.layer === 'db' ? 'db' : 'app') + '-' + zone.id, zone.name)
    return [{ ...instance, state: step === 3 ? 'pending' : 'running' }]
  }) : []
  const inventory: AwsInventory = {
    source: 'aws', region: cloud.region, project: scope, collected_at: at, stack_id: scope,
    vpc: step == null ? null : { id: vpcId, name: 'albatross-demo-vpc', cidrs: [cloud.cidr], state: step === 0 ? 'pending' : 'available' },
    subnets, instances: aws,
    internet_gateways: step != null && step > 0 ? [{ id: gateway, name: 'demo-igw', state: 'attached' }] : [],
    nat_gateways: step != null && step >= 2 ? cloud.zones.map(({ id }) => ({
      id: 'nat-demo-' + id.toLowerCase(), subnet_id: 'subnet-demo-public-' + id,
      name: 'demo-nat-' + id.toLowerCase(), state: step === 2 ? 'pending' : 'available', connectivity_type: 'public',
    })) : [],
    database_route: step != null && step >= 4 ? {
      endpoint: cloud.databaseRoute.endpoint, port: 5432, target_id: cloud.databaseRoute.primaryNodeId,
    } : null,
  }

  const traffic: TrafficSnapshot | undefined = step != null && step >= 4 ? {
    source: 'aws-elbv2', vpc_id: vpcId, collected_at: at, probes: [], probe_error: null,
    edges: [{ arn: alb, name: cloud.ingress.name, scheme: 'internet-facing', state: step === 4 ? 'provisioning' : 'active',
      subnet_ids: subnets.filter(({ exposure }) => exposure === 'public').map(({ id }) => id),
      listeners: [{ protocol: 'HTTPS', port: 443, routes: cloud.ingress.routes.map(({ path, layer }) => ({
        id: layer, paths: [path], hosts: [], other_conditions: [], default: path === '/', forward: [{ group_arn: layer, weight: null }],
      })) }],
      groups: cloud.ingress.routes.map(({ layer, service }) => ({ arn: layer, name: service, port: layer === 'web' ? 80 : 8000, target_type: 'instance' })),
    }],
    health: cloud.ingress.routes.map(({ layer }) => ({ group_arn: layer,
      targets: aws.filter(({ role }) => role === layer).map((node) => ({ id: node.id, port: null, node_id: node.id, zone: node.availability_zone,
        state: down.has(node.id) ? 'unhealthy' : 'healthy' })),
    })),
  } : undefined

  return { inventory, local, traffic }
}
