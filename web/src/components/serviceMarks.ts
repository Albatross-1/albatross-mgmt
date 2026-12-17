// 상태 수집기의 서비스 이름과 로고 파일명을 한 곳에서 연결한다.
const services = [
  { name: 'NGINX', mark: 'nginx' },
  { name: 'FastAPI', mark: 'fastapi' },
  { name: 'PostgreSQL', mark: 'postgresql' },
  { name: 'Grafana', mark: 'grafana' },
  { name: 'Loki', mark: 'loki' },
  { name: 'Prometheus', mark: 'prometheus' },
]
const byName = new Map(services.map((service) => [service.name.toLowerCase(), service]))

export function serviceIdentity(name: string) {
  return byName.get(name.trim().toLowerCase())
}
