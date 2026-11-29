import { useEffect, useId, useRef, useState } from 'react'
import { Play, Square } from 'lucide-react'
import { formatTime } from './time'

type Stage = { seq: number; step: string; status: string; code: string }
type Action = 'start' | 'stop'
type Deployment = {
  run_id: string; source_revision: string; status: 'queued' | 'running' | 'succeeded' | 'failed'
  action: Action
  retry_of: string | null; created_at: string; vpc_id: string | null; vpn_endpoint_id: string | null; events: Stage[]
}
type Lifecycle = {
  state: string; code: string; vpc_id: string | null; observed_at: string | null
  can_start: boolean; can_stop: boolean
}
type DeploymentList = { source_revision: string; runs: Deployment[]; lifecycle: Lifecycle }
type SubmitRequest = { id: string; retry_of: string | null }

const actionLabels: Record<Action, string> = { start: '서비스 가동', stop: '서비스 중지' }
const lifecycleLabels: Record<string, string> = {
  absent: '가동 대상 없음', not_deployed: '가동 준비 완료', stopped: '중지 확인', running: '가동 중',
  partial: '일부 서비스만 가동', unknown: '배포 대상 확인 중', starting: '가동 실행 중', stopping: '중지 실행 중',
}
const statusLabels: Record<string, string> = {
  queued: '대기 중', running: '진행 중', succeeded: '완료', failed: '실패', skipped: '건너뜀',
}
const stageLabels: Record<string, string> = {
  source: '배포 소스 버전', terraform: 'Terraform 출력', vpn: 'Client VPN', inventory: '인벤토리와 사설 SSH 경로', ssh: 'SSH 호스트 키와 OS',
  deployment: '플레이북 실행', preflight: '배포 준비', prepare_hosts: '호스트 준비', telegraf: 'Telegraf',
  scap: 'OpenSCAP', postgresql: 'PostgreSQL', fastapi: 'FastAPI', nginx: 'Nginx', initial_backup: '초기 백업',
  postgresql_verify: 'PostgreSQL 쿼리', fastapi_verify: 'FastAPI DB 조회', nginx_verify: 'Nginx 응답',
  postgresql_stop: 'PostgreSQL 중지', fastapi_stop: 'FastAPI 중지', nginx_stop: 'Nginx 중지',
}
const stageDetails: Record<string, string> = {
  source_changed: '등록한 버전과 실행기의 플레이북이 일치하지 않습니다.',
  source_unavailable: '등록한 플레이북을 읽을 수 없습니다.',
  source_verified: '서버에 등록된 플레이북 버전을 확인했습니다.',
  terraform_outputs_missing: '현재 스택의 Terraform 출력이 없습니다. 인프라를 먼저 구성하세요.',
  terraform_scope: 'Terraform 출력과 등록된 AWS 계정·VPC가 일치하지 않습니다.',
  terraform_busy: 'Terraform 작업이 실행 중입니다. 작업이 끝난 뒤 다시 시도하세요.',
  terraform_state_changed: '배포 준비 중 Terraform 상태가 변경됐습니다.',
  vpn_output_missing: '현재 스택에 Client VPN 엔드포인트 출력이 없습니다.',
  vpn_scope: 'Terraform이 가리키는 VPN과 선택한 VPC, 리전 또는 TCP 443 설정이 일치하지 않습니다.',
  vpn_pending: 'Client VPN 연결, 라우팅 또는 인증 규칙이 아직 준비되지 않았습니다.',
  vpn_profile_invalid: '스택의 기존 OpenVPN 프로필을 확인할 수 없습니다.',
  vpn_start_failed: 'OpenVPN 서비스를 시작하지 못했습니다.',
  vpn_public_443_unreachable: '관리 VM에서 현재 Client VPN의 외부 TCP 443에 연결할 수 없습니다.',
  vpn_private_ssh_unreachable: '이 스택의 VPN을 통한 사설 TCP 22 연결을 확인할 수 없습니다.',
  vpn_profile_refreshed: '이전 VPN 프로필을 현재 엔드포인트로 갱신했고 외부 TCP 443에 연결했습니다.',
  vpn_tcp_443_verified: '현재 VPN 엔드포인트의 외부 TCP 443에 연결했습니다.',
  vpn_private_22_verified: '등록된 모든 대상의 사설 TCP 22가 이 스택의 VPN 장치를 사용합니다.',
  inventory_mismatch: '등록 인벤토리가 AWS의 인스턴스 ID·역할·사설 IP와 일치하지 않습니다.',
  ssh_keys_unavailable: 'EC2 부팅 로그에서 검증 가능한 SSH 호스트 키를 찾지 못했습니다.',
  ssh_or_os_unverified: '등록한 호스트 키·서버 인증 또는 OS 버전을 확인하지 못했습니다.',
  ssh_and_os_verified: '등록한 호스트 키로 접속해 관리 대상의 OS를 확인했습니다.',
  aws_lookup_failed: '등록된 AWS 계정에서 현재 리소스 지정을 확인하지 못했습니다.',
  credentials_missing: '이 스택의 서버 배포 자격 증명 또는 Vault 파일이 준비되지 않았습니다.',
  artifacts_missing: '배포에 필요한 API 소스, Web 빌드 또는 실행 파일이 준비되지 않았습니다.',
  deployment_busy: '이 스택의 다른 서비스 배포가 실행 중입니다.',
  worker_interrupted: '실행기가 중단됐습니다. 실행 결과를 확인한 뒤 재시도하세요.',
  playbook_failed: '플레이북 실행이 실패했습니다. 실패한 단계를 확인하세요.',
  ansible_timeout: 'Ansible 실행이 제한 시간을 초과했습니다.',
  service_verification_failed: '이 단계의 실제 응답을 확인하지 못했습니다.',
  postgresql_verified: '운영 PostgreSQL에 연결해 SELECT 1 결과를 확인했습니다.',
  fastapi_verified: '등록된 모든 FastAPI가 선택 스택의 PostgreSQL을 조회했습니다.',
  nginx_verified: '등록된 모든 Nginx의 HTTP 200과 노드 식별값을 확인했습니다.',
  no_workload_targets: '등록 AWS 계정에서 가동할 EC2가 없습니다. 인프라를 먼저 구성하세요.',
  state_busy: '이 스택의 Terraform 또는 서비스 작업이 진행 중입니다.',
  observe_verification_failed: '서버의 systemd 상태 또는 포트를 확인하지 못했습니다.',
  observation_failed: '등록된 서버의 가동 상태를 확인하지 못했습니다.',
  database_target_unavailable: '사설 DNS가 가리키는 등록 PostgreSQL 대상을 확인하지 못했습니다.',
  start_verification_failed: '서비스 가동 상태 또는 리스닝 포트를 확인하지 못했습니다.',
  stop_verification_failed: '서비스 유닛의 중지 또는 포트 종료를 확인하지 못했습니다.',
  stop_verified: '서비스가 중지됐고 해당 포트가 닫혔습니다.',
}
class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly code?: string) { super(message) }
}

async function api<T>(path: string, signal: AbortSignal, body?: object, key?: string): Promise<T> {
  const response = await fetch(path, {
    signal, cache: 'no-store', credentials: 'same-origin',
    ...(body && {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Albatross-Ansible': '1', ...(key && { 'Idempotency-Key': key }) },
      body: JSON.stringify(body),
    }),
  })
  if (!response.ok) {
    const value = await response.json().catch(() => undefined)
    throw new ApiError(value?.detail?.message ?? `Ansible 요청에 실패했습니다. (HTTP ${response.status})`, response.status, value?.detail?.code)
  }
  return response.json() as Promise<T>
}

function message(error: unknown) {
  return error instanceof ApiError ? error.message : 'Ansible 실행기와 연결하지 못했습니다.'
}

function RunDetails({ run }: { run: Deployment }) {
  const stages = new Map(run.events.map((entry) => [entry.step, entry]))
  return <div className="panel-body ansible-run" data-run-id={run.run_id}>
    <p><strong>{actionLabels[run.action] ?? actionLabels.start} {statusLabels[run.status]}</strong> · 실행 ID <code>{run.run_id}</code></p>
    <p>소스 버전 <code>{run.source_revision}</code></p>
    {run.vpc_id && <p>VPC <code>{run.vpc_id}</code>{run.vpn_endpoint_id && <> · Client VPN <code>{run.vpn_endpoint_id}</code></>}</p>}
    {run.retry_of && <p>재시도 이전 실행 <code>{run.retry_of}</code></p>}
    {stages.size > 0 && <ol className="ansible-stages">
      {[...stages.values()].map((stage) => <li key={stage.step} data-status={stage.status}>
        <strong>{stageLabels[stage.step] ?? stage.step}</strong> · {statusLabels[stage.status]}
        {(stageDetails[stage.code] || stage.status === 'failed') && <span>{stageDetails[stage.code] ?? stage.code}</span>}
      </li>)}
    </ol>}
  </div>
}

export function AnsibleDeployment({ stackId, active }: { stackId: string; active: boolean }) {
  const base = '/api/stacks/' + encodeURIComponent(stackId) + '/ansible/deployments'
  const storage = 'albatross-ansible-release-deployment:' + stackId
  const title = useId()
  const submitRequest = useRef<AbortController | undefined>(undefined)
  const pending = useRef<Partial<Record<Action, SubmitRequest>>>({})
  const responseVersion = useRef(0)
  const [release, setRelease] = useState<string>()
  const [runs, setRuns] = useState<Deployment[]>([])
  const [lifecycle, setLifecycle] = useState<Lifecycle>()
  const [notice, setNotice] = useState('')
  const [loadError, setLoadError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!active) return
    const request = new AbortController()
    let refreshing = false
    async function refresh() {
      if (refreshing) return
      refreshing = true
      const version = responseVersion.current
      try {
        const deployments = await api<DeploymentList>(base, request.signal)
        if (request.signal.aborted || responseVersion.current !== version) return
        setRelease(deployments.source_revision)
        setRuns(deployments.runs)
        setLifecycle(deployments.lifecycle)
        setLoadError('')
      } catch (error) {
        if (!request.signal.aborted) setLoadError(message(error))
      } finally {
        refreshing = false
      }
    }
    void refresh()
    const timer = window.setInterval(refresh, 4000)
    return () => { request.abort(); window.clearInterval(timer); submitRequest.current?.abort() }
  }, [base, active])

  function clearPending(action: Action) {
    delete pending.current[action]
    try { sessionStorage.removeItem(storage + ':' + action) } catch { /* The server outcome is already known. */ }
  }

  async function deploy(action: Action) {
    if (!release || submitRequest.current) return
    const controller = new AbortController()
    submitRequest.current = controller
    const actionStorage = storage + ':' + action
    if (!pending.current[action]) {
      try { pending.current[action] = JSON.parse(sessionStorage.getItem(actionStorage) ?? 'null') ?? undefined }
      catch { /* A new key can be generated if storage is unavailable. */ }
    }
    const latest = runs[0]
    const request = pending.current[action] ?? {
      id: crypto.randomUUID(),
      retry_of: latest?.status === 'failed' && latest.action === action
        && latest.vpc_id === lifecycle?.vpc_id ? latest.run_id : null,
    }
    pending.current[action] = request
    try { sessionStorage.setItem(actionStorage, JSON.stringify(request)) } catch { /* The current tab retains the key. */ }
    setSubmitting(true)
    setNotice('')
    try {
      const result = await api<Deployment>(base, controller.signal, { action, retry_of: request.retry_of }, request.id)
      clearPending(action)
      if (!controller.signal.aborted) {
        responseVersion.current++
        setRuns((previous) => [result, ...previous.filter((run) => run.run_id !== result.run_id)]
          .sort((a, b) => b.created_at.localeCompare(a.created_at)))
      }
    } catch (error) {
      if (error instanceof ApiError && error.status < 500) clearPending(action)
      if (!controller.signal.aborted) setNotice(message(error))
    } finally {
      submitRequest.current = undefined
      setSubmitting(false)
    }
  }

  const run = runs[0]
  const working = run?.status === 'queued' || run?.status === 'running'
  const disabled = loadError !== '' || !release || submitting || working
  const state = working ? (run.action === 'stop' ? 'stopping' : 'starting') : lifecycle?.state
  const reason = !working && lifecycle && stageDetails[lifecycle.code]
  return <section className="card panel ansible-deployment" aria-labelledby={title}>
    <header className="panel-heading">
      <h2 id={title}>예시 서비스</h2>
      <div className="inventory-actions">
        <button className="btn btn-primary ops-button" type="button"
          disabled={disabled || !lifecycle?.can_start} onClick={() => void deploy('start')}>
          <Play size={14} aria-hidden="true" />서비스 가동
        </button>
        <button className="btn btn-outline ops-button" type="button"
          disabled={disabled || !lifecycle?.can_stop} onClick={() => void deploy('stop')}>
          <Square size={14} aria-hidden="true" />서비스 중지
        </button>
      </div>
    </header>
    <div className="panel-body ansible-run" role="status">
      <strong>{lifecycleLabels[state ?? 'unknown']}</strong>
      {lifecycle?.vpc_id && <> · VPC <code>{lifecycle.vpc_id}</code></>}
      {lifecycle?.observed_at && <> · <time dateTime={lifecycle.observed_at}>{formatTime(Date.parse(lifecycle.observed_at))} KST</time></>}
      {reason && <p>{reason}</p>}
    </div>
    {release && <p className="panel-body ansible-run subtle">등록된 배포 버전 <code>{release}</code></p>}
    {notice && <p className="panel-body" role="alert">{notice}</p>}
    {loadError && <p className="panel-body" role="alert">{loadError}</p>}
    {run ? <RunDetails run={run} /> : release && <p className="panel-body subtle">서비스 배포 이력이 없습니다.</p>}
    {runs.length > 1 && <details className="panel-body">
      <summary>이전 실행 {runs.length - 1}건</summary>
      {runs.slice(1).map((entry) => <RunDetails key={entry.run_id} run={entry} />)}
    </details>}
  </section>
}
