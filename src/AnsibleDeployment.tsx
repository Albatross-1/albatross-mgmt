import { useEffect, useId, useRef, useState } from 'react'
import { FileCode2 } from 'lucide-react'
import type { TerraformSourceFile } from './TerraformSourceWorkspace'
import { SourceWorkspace } from './TerraformSourceWorkspace'

type Source = { revision: string; approved_revision: string | null; files: TerraformSourceFile[] }
type Diagnostic = { path: string | null; line: number | null; column: number | null; code: string }
type Validation = {
  validation_id: string; status: 'queued' | 'running' | 'succeeded' | 'failed'; errors: Diagnostic[]
}
type Stage = { seq: number; step: string; status: string; code: string }
type Deployment = {
  run_id: string; approved_revision: string; status: 'queued' | 'running' | 'succeeded' | 'failed'
  retry_of: string | null; vpc_id: string | null; vpn_endpoint_id: string | null; events: Stage[]
}
type Request = { id: string; approved_revision: string; retry_of: string | null }

const roleLabels = { example_db: 'PostgreSQL', example_api: 'FastAPI', example_web: 'Nginx', priority_proxy: 'HAProxy' }
const statusLabels: Record<string, string> = {
  queued: '대기 중', running: '진행 중', succeeded: '완료', failed: '실패', skipped: '건너뜀',
}
const stageLabels: Record<string, string> = {
  terraform: 'Terraform 출력', vpn: 'Client VPN', inventory: '인벤토리와 사설 SSH 경로', ssh: 'SSH 호스트 키와 OS',
  deployment: '플레이북 실행', preflight: '배포 준비', prepare_hosts: '호스트 준비', telegraf: 'Telegraf',
  scap: 'OpenSCAP', postgresql: 'PostgreSQL', fastapi: 'FastAPI', nginx: 'Nginx', initial_backup: '초기 백업',
  postgresql_verify: 'PostgreSQL 쿼리', fastapi_verify: 'FastAPI DB 조회', nginx_verify: 'Nginx 응답',
}
const stageDetails: Record<string, string> = {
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
}
const diagnosticLabels: Record<string, string> = {
  yaml_syntax: 'YAML 문법을 확인하세요.',
  ansible_syntax: '플레이북의 Ansible 구문과 역할 참조를 확인하세요.',
  validator_unavailable: '격리 검증 실행기에 연결하지 못했습니다.',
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

function AnsibleEditor({ base, stackName, onSaved, onClose }: {
  base: string; stackName: string; onSaved: (revision: string) => void; onClose: () => void
}) {
  const title = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const editor = useRef<HTMLTextAreaElement>(null)
  const request = useRef<AbortController | undefined>(undefined)
  const target = useRef<Diagnostic | undefined>(undefined)
  const [source, setSource] = useState<Source>()
  const [selected, setSelected] = useState('deploy.yml')
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [validation, setValidation] = useState<Validation>()
  const [busy, setBusy] = useState<'load' | 'validate' | 'save'>()
  const [error, setError] = useState('')

  function start() {
    request.current?.abort()
    request.current = new AbortController()
    setError('')
    return request.current.signal
  }

  async function refresh() {
    const signal = start()
    setBusy('load')
    try {
      const next = await api<Source>(base + '/source', signal)
      setValidation(undefined)
      setSource(next)
      setDraft((previous) => Object.fromEntries(Object.entries(previous).filter(
        ([path, content]) => next.files.some((file) => file.path === path && file.editable && file.content !== content),
      )))
    } catch (error) {
      if (!signal.aborted) setError(message(error))
    } finally {
      if (!signal.aborted) setBusy(undefined)
    }
  }

  useEffect(() => {
    dialog.current?.showModal()
    void refresh()
    return () => request.current?.abort()
  }, [base])

  useEffect(() => {
    if (validation?.status !== 'queued' && validation?.status !== 'running') return
    const request = new AbortController()
    const timer = window.setTimeout(async () => {
      try {
        const result = await api<Validation>(base + '/validations/' + validation.validation_id, request.signal)
        if (!request.signal.aborted) setValidation(result)
      } catch (error) {
        if (!request.signal.aborted) {
          setError(message(error))
          setValidation(undefined)
        }
      }
    }, 800)
    return () => { window.clearTimeout(timer); request.abort() }
  }, [base, validation])

  function selectDiagnostic(error: Diagnostic) {
    if (!error.path || !source?.files.some(({ path }) => path === error.path)) return
    target.current = error
    if (error.path === selected) focusDiagnostic()
    else setSelected(error.path)
  }

  function focusDiagnostic() {
    const textarea = editor.current
    const error = target.current
    if (!textarea || !error) return
    textarea.focus()
    if (error.line) {
      const lines = textarea.value.split('\n')
      const offset = lines.slice(0, error.line - 1).join('\n').length + (error.line > 1 ? 1 : 0)
      textarea.setSelectionRange(offset + (error.column ?? 1) - 1, offset + (lines[error.line - 1]?.length ?? 0))
      textarea.scrollTop = (error.line - 2) * (parseFloat(getComputedStyle(textarea).lineHeight) || 20)
    }
    target.current = undefined
  }
  useEffect(focusDiagnostic, [selected])

  async function validate() {
    if (!source) return
    const signal = start()
    setValidation(undefined)
    setBusy('validate')
    try {
      const result = await api<Validation>(base + '/validations', signal, {
        base_revision: source.revision, files: Object.entries(draft).map(([path, content]) => ({ path, content })),
      })
      if (!signal.aborted) setValidation(result)
    } catch (error) {
      if (!signal.aborted) setError(message(error))
    } finally {
      if (!signal.aborted) setBusy(undefined)
    }
  }

  async function save() {
    if (validation?.status !== 'succeeded') return
    const signal = start()
    setBusy('save')
    try {
      const result = await api<{ approved_revision: string }>(
        base + '/validations/' + validation.validation_id + '/approve', signal, { approved: true },
      )
      if (signal.aborted) return
      onSaved(result.approved_revision)
      dialog.current?.close()
    } catch (error) {
      if (!signal.aborted) setError(message(error))
    } finally {
      if (!signal.aborted) setBusy(undefined)
    }
  }

  return <dialog ref={dialog} className="console-source-dialog" aria-labelledby={title} onClose={onClose}>
    <div className="console-source-header">
      <h3 id={title}>Ansible 파일</h3>
      <p><strong>{stackName}</strong> · {source?.approved_revision ? '승인 저장본' : '등록 원본'}</p>
    </div>
    {source && <SourceWorkspace title="Ansible" files={source.files} selected={source.files.find((file) => file.path === selected)}
      editor={editor} draft={draft} folderLabels={roleLabels} onSelect={setSelected}
      canEdit={(file) => file.editable === true && busy !== 'save'}
      onEdit={(file, content) => {
        request.current?.abort()
        setBusy(undefined)
        setValidation(undefined)
        setError('')
        setDraft((previous) => {
          const edited = { ...previous }
          if (content === file.content) delete edited[file.path]
          else edited[file.path] = content
          return edited
        })
      }} />}
    {error && <p className="console-destroy-state is-error" role="alert">{error}</p>}
    {validation && <div className="panel-body" aria-live="polite">
      {validation.status === 'succeeded' ? <p>격리 검증을 통과했습니다. 확인한 초안을 승인할 수 있습니다.</p>
        : validation.status === 'failed' ? <ul className="ansible-diagnostics">
          {validation.errors.map((item, index) => <li key={index}>
            {item.path && <button type="button" className="btn btn-text ops-button" onClick={() => selectDiagnostic(item)}>
              <code>{item.path}{item.line ? `:${item.line}` : ''}{item.column ? `:${item.column}` : ''}</code>
            </button>}{' '}{diagnosticLabels[item.code] ?? '검증에 실패했습니다.'}
          </li>)}
        </ul> : <p>운영 자격 증명이 없는 격리 환경에서 검증 중입니다.</p>}
    </div>}
    <div className="inventory-actions">
      <button className="btn btn-outline ops-button" type="button" onClick={() => dialog.current?.close()}>닫기</button>
      <button className="btn btn-outline ops-button" type="button" disabled={Boolean(busy)} onClick={refresh}>최신 원문 읽기</button>
      <button className="btn btn-primary ops-button" type="button"
        disabled={!source || Boolean(busy) || validation?.status === 'queued' || validation?.status === 'running'}
        onClick={validate}>초안 검증</button>
      <button className="btn btn-outline ops-button" type="button" disabled={validation?.status !== 'succeeded' || Boolean(busy)}
        onClick={save}>검증한 초안 승인 저장</button>
    </div>
  </dialog>
}

function RunDetails({ run }: { run: Deployment }) {
  const stages = new Map(run.events.map((entry) => [entry.step, entry]))
  return <div className="panel-body ansible-run" data-run-id={run.run_id}>
    <p><strong>{statusLabels[run.status]}</strong> · 실행 ID <code>{run.run_id}</code></p>
    <p>소스 버전 <code>{run.approved_revision}</code></p>
    {run.vpc_id && <p>VPC <code>{run.vpc_id}</code>{run.vpn_endpoint_id && <> · Client VPN <code>{run.vpn_endpoint_id}</code></>}</p>}
    {run.retry_of && <p>재시도 이전 실행 <code>{run.retry_of}</code></p>}
    {stages.size > 0 && <ol className="ansible-stages">
      {[...stages.values()].map((stage) => <li key={stage.step} data-status={stage.status}>
        <strong>{stageLabels[stage.step] ?? stage.step}</strong> · {statusLabels[stage.status]}
        {stageDetails[stage.code] && <span>{stageDetails[stage.code]}</span>}
      </li>)}
    </ol>}
  </div>
}

export function AnsibleDeployment({ stackId, stackName, active }: { stackId: string; stackName: string; active: boolean }) {
  const base = '/api/stacks/' + encodeURIComponent(stackId) + '/ansible'
  const storage = 'albatross-ansible-deployment:' + stackId
  const title = useId()
  const opener = useRef<HTMLButtonElement>(null)
  const submitRequest = useRef<AbortController | undefined>(undefined)
  const [open, setOpen] = useState(false)
  const [source, setSource] = useState<Source>()
  const [runs, setRuns] = useState<Deployment[]>([])
  const [notice, setNotice] = useState('')
  const [loadError, setLoadError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!active) return
    const request = new AbortController()
    async function refresh() {
      try {
        const [source, deployments] = await Promise.all([
          api<Source>(base + '/source', request.signal),
          api<{ runs: Deployment[] }>(base + '/deployments', request.signal),
        ])
        if (request.signal.aborted) return
        setSource(source)
        setRuns(deployments.runs)
        setLoadError('')
      } catch (error) {
        if (!request.signal.aborted) setLoadError(message(error))
      }
    }
    void refresh()
    const timer = window.setInterval(refresh, 4000)
    return () => { request.abort(); window.clearInterval(timer); submitRequest.current?.abort() }
  }, [base, active])

  async function deploy() {
    const approved = source?.approved_revision
    if (!approved || submitting) return
    submitRequest.current?.abort()
    const controller = new AbortController()
    submitRequest.current = controller
    const retryOf = runs[0]?.status === 'failed' ? runs[0].run_id : null
    let request: Request | undefined
    try { request = JSON.parse(sessionStorage.getItem(storage) ?? 'null') ?? undefined } catch { /* A new key is safe before submission. */ }
    if (request?.approved_revision !== approved) {
      request = { id: crypto.randomUUID(), approved_revision: approved, retry_of: retryOf }
    }
    try { sessionStorage.setItem(storage, JSON.stringify(request)) } catch { /* The mounted control still prevents double submission. */ }
    setSubmitting(true)
    setNotice('')
    try {
      const result = await api<Deployment>(base + '/deployments', controller.signal,
        { approved_revision: request.approved_revision, retry_of: request.retry_of }, request.id)
      try { sessionStorage.removeItem(storage) } catch { /* The response has already been received. */ }
      if (!controller.signal.aborted) setRuns((previous) => [result, ...previous.filter((run) => run.run_id !== result.run_id)])
    } catch (error) {
      if (error instanceof ApiError && error.status < 500) {
        try { sessionStorage.removeItem(storage) } catch { /* The server rejected the request. */ }
      }
      if (!controller.signal.aborted) setNotice(message(error))
    } finally {
      setSubmitting(false)
    }
  }

  const run = runs[0]
  return <section className="card panel ansible-deployment" aria-labelledby={title}>
    <header className="panel-heading">
      <h2 id={title}><FileCode2 size={16} aria-hidden="true" />Ansible 서비스 배포</h2>
      <div className="inventory-actions">
        <button ref={opener} className="btn btn-outline ops-button" type="button" onClick={() => setOpen(true)}>Ansible 파일</button>
        <button className="btn btn-primary ops-button" type="button"
          disabled={!source?.approved_revision || submitting || run?.status === 'queued' || run?.status === 'running'}
          onClick={deploy}>{run?.status === 'failed' ? '서비스 배포 재시도' : '서비스 배포'}</button>
      </div>
    </header>
    {notice && <p className="panel-body" role="status">{notice}</p>}
    {loadError && <p className="panel-body" role="alert">{loadError}</p>}
    {run ? <RunDetails run={run} /> : source && <p className="panel-body subtle">
      {source.approved_revision ? '승인 저장본이 배포를 기다리고 있습니다.' : 'Ansible 파일을 열어 초안을 검증하고 승인하세요.'}
    </p>}
    {runs.length > 1 && <details className="panel-body">
      <summary>이전 실행 {runs.length - 1}건</summary>
      {runs.slice(1).map((entry) => <RunDetails key={entry.run_id} run={entry} />)}
    </details>}
    {active && open && <AnsibleEditor base={base} stackName={stackName}
      onClose={() => { setOpen(false); opener.current?.focus() }}
      onSaved={(revision) => {
        setSource((previous) => previous && { ...previous, approved_revision: revision })
        setNotice('검증한 초안을 승인 저장했습니다.')
      }} />}
  </section>
}
