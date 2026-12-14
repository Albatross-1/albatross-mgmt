import { useEffect, useState } from 'react'
import { requestJson } from '../../api/client.ts'
import { usePageVisible } from '../../observations/visibility'
import { ChevronDown, CircleSlash, Clock3, ListChecks, Package, ShieldCheck } from 'lucide-react'
import { formatDateTime, formatDateTimeWithSeconds } from '../../utils/time'
import { ResourceMark } from '../../components/visuals'
import type { ResourceStatus } from '../../components/visuals'
import { stopBackup, stopBackupNextStep, stopBackupReasons } from './stopBackup'
import '../../consoleDisclosure.css'

type Stage = { seq: number; step: string; status: string; code: string; backup_id?: string; backup_at?: string | null }
export type Action = 'start' | 'stop'
export type Deployment = {
  stack_id: string
  run_id: string; source_revision: string; status: 'queued' | 'running' | 'succeeded' | 'failed'
  action: Action
  retry_of: string | null; created_at: string; vpc_id: string | null; vpn_endpoint_id: string | null; events: Stage[]
}

const statusLabels: Record<string, string> = {
  queued: '대기 중', running: '진행 중', succeeded: '완료', failed: '실패', skipped: '건너뜀',
}
const stageLabels: Record<string, string> = {
  source: '배포 소스 버전', terraform: '인프라 확인', vpn: 'Client VPN', inventory: '인벤토리와 사설 SSH 경로', ssh: 'SSH 호스트 키와 OS',
  deployment: '플레이북 실행', preflight: '배포 준비', prepare_hosts: '호스트 준비', telegraf: 'Telegraf 설정',
  scap: 'OpenSCAP', postgresql: 'PostgreSQL', fastapi: 'FastAPI', nginx: 'Nginx', initial_backup: '초기 백업', logs: 'Loki 로그 수집',
  postgresql_verify: 'PostgreSQL 쿼리', fastapi_verify: 'FastAPI DB 조회', nginx_verify: 'Nginx 응답',
  postgresql_stop: 'PostgreSQL 중지', fastapi_stop: 'FastAPI 중지', nginx_stop: 'Nginx 중지',
  stop_backup: '중지 전 DB 백업',
}
export const stageDetails: Record<string, string> = {
  ...stopBackupReasons,
  backup_running: 'DB를 멈추기 전에 S3에 백업합니다.',
  backup_verified: 'S3에서 백업과 덤프 크기를 확인했습니다.',
  earlier_backup_kept: '앞선 중지에서 확인한 백업을 유지합니다.',
  backup_disabled: 'S3 백업이 꺼진 스택입니다.',
  database_not_installed: 'PostgreSQL을 설치하기 전입니다.',
  application_database_absent: '백업할 앱 DB가 없습니다.',
  source_changed: '등록한 버전과 실행기의 플레이북이 일치하지 않습니다.',
  source_unavailable: '등록한 플레이북을 읽을 수 없습니다.',
  source_verified: '서버에 등록된 플레이북 버전을 확인했습니다.',
  terraform_outputs_missing: '현재 스택의 Terraform 출력이 없습니다. 인프라를 먼저 구성하세요.',
  terraform_scope: '선택한 스택의 Terraform 상태와 AWS 리소스를 확인하세요.',
  terraform_busy: '인프라 작업이 끝난 뒤 배포를 다시 시도하세요.',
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
  inventory_mismatch: '등록된 서버의 EC2 ID, 역할 또는 사설 IP가 현재 AWS와 일치하지 않습니다.',
  inventory_configuration_invalid: 'Terraform 인벤토리의 역할 그룹과 사설 SSH 설정을 확인하세요.',
  ec2_stopped: '중지된 EC2가 있습니다. 서비스를 가동하려면 먼저 EC2를 시작하세요.',
  ec2_state_changing: 'EC2 상태가 바뀌는 중입니다. 전환이 끝난 뒤 다시 시도하세요.',
  ssh_keys_unavailable: 'EC2 부팅 로그에서 검증 가능한 SSH 호스트 키를 찾지 못했습니다.',
  ssh_or_os_unverified: '등록한 호스트 키·서버 인증 또는 OS 버전을 확인하지 못했습니다.',
  ssh_and_os_verified: '등록한 호스트 키로 접속해 관리 대상의 OS를 확인했습니다.',
  aws_lookup_failed: '등록된 AWS 계정에서 현재 리소스 지정을 확인하지 못했습니다.',
  credentials_missing: '이 스택의 서버 배포 자격 증명 또는 Vault 파일이 준비되지 않았습니다. 이미 배포한 적이 있거나 Vault 파일이 하나만 있으면 자동으로 만들지 않습니다.',
  vault_generated: '처음 가동하는 스택이라 Vault와 암호 파일을 새로 만들었습니다.',
  vault_generation_failed: 'Vault를 자동으로 만들지 못했습니다. 관리 VM의 recovery 폴더 권한과 Ansible 이미지를 확인하세요.',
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
  log_collection_check: '스택에 등록된 Loki 주소로 로그 수집기를 설정합니다.',
  log_collection_ready: 'Telegraf 설정과 지표 응답을 확인했습니다. 전송된 로그는 EC2 상세에서 확인할 수 있습니다.',
  log_collection_unconfigured: '같은 가용 영역에 등록된 Loki가 없습니다.',
  log_collection_failed: '로그 수집기의 설치 또는 준비 상태를 확인하지 못했습니다.',
  already_running: '이미 가동 중 · 서비스 변경 없음',
  already_stopped: '이미 중지됨 · 변경 없음',
}

const actionLabel = { start: '가동', stop: '중지' }

const runMarks: Record<Deployment['status'], ResourceStatus> = {
  queued: { tone: 'muted', icon: Clock3, label: '대기 중' },
  running: { tone: 'blue', label: '진행 중' },
  succeeded: { tone: 'good', label: '완료' },
  failed: { tone: 'bad', label: '실패' },
}

const stageMarks: Record<string, ResourceStatus> = {
  queued: { tone: 'muted', icon: Clock3, label: statusLabels.queued },
  running: { tone: 'blue', label: statusLabels.running },
  succeeded: { tone: 'good', label: statusLabels.succeeded },
  failed: { tone: 'bad', label: statusLabels.failed },
  skipped: { tone: 'muted', icon: CircleSlash, label: statusLabels.skipped },
}

const phases = [
  { label: '배포 준비', Icon: ListChecks, steps: ['source', 'terraform', 'vpn', 'inventory', 'ssh', 'preflight', 'prepare_hosts'] },
  { label: '서비스 설치', Icon: Package, steps: ['telegraf', 'postgresql', 'fastapi', 'nginx', 'initial_backup', 'logs'] },
  { label: '응답 확인', Icon: ShieldCheck, steps: ['postgresql_verify', 'fastapi_verify', 'nginx_verify'] },
]
const waitingMark: ResourceStatus = { tone: 'muted', label: '확인 대기' }

function latestStages(events: Stage[]) {
  const byStep = new Map<string, Stage>()
  for (const stage of [...events].sort((a, b) => b.seq - a.seq)) {
    if (!byStep.has(stage.step)) byStep.set(stage.step, stage)
  }
  return Array.from(byStep.values()).reverse()
}

function RunTime({ at }: { at: string }) {
  return <time className="mono" dateTime={at}>{formatDateTime(Date.parse(at))} KST</time>
}

function RunDetails({ run, registeredRevision, stages }: { run: Deployment; registeredRevision?: string; stages: Stage[] }) {
  return <div className="deployment-details">
    <dl>
      <div><dt>실행 ID</dt><dd><code>{run.run_id}</code></dd></div>
      <div><dt>사용한 버전</dt><dd><code>{run.source_revision}</code></dd></div>
      {registeredRevision && <div><dt>등록된 버전</dt><dd><code>{registeredRevision}</code></dd></div>}
      {run.vpc_id && <div><dt>VPC</dt><dd><code>{run.vpc_id}</code></dd></div>}
      {run.vpn_endpoint_id && <div><dt>Client VPN</dt><dd><code>{run.vpn_endpoint_id}</code></dd></div>}
      {run.retry_of && <div><dt>이전 실행</dt><dd><code>{run.retry_of}</code></dd></div>}
    </dl>
    {stages.length > 0 && <ol className="deployment-stages" aria-label="실행 단계별 결과">
      {stages.map((stage) => <li key={stage.step}>
        <ResourceMark status={stageMarks[stage.status] ?? waitingMark} />
        <div><strong>{stageLabels[stage.step] ?? stage.step}</strong>
          {stageDetails[stage.code] && <p>{stageDetails[stage.code]}</p>}
          {stage.backup_id && <p><code>{stage.backup_id}</code>{stage.backup_at && <> · <RunTime at={stage.backup_at} /></>}</p>}
        </div>
      </li>)}
    </ol>}
  </div>
}

function RunPhases({ run, stages }: { run: Deployment; stages: Stage[] }) {
  const runPhases = run.action === 'stop' ? [
    phases[0],
    { label: '서비스 중지', Icon: ShieldCheck, steps: ['nginx_stop', 'fastapi_stop', 'postgresql_stop'] },
  ] : stages.some(({ step }) => phases[1].steps.includes(step)) ? phases : [phases[0], phases[2]]
  const grouped = runPhases.map(({ steps }) => stages.filter(({ step }) => steps.includes(step)))
  const lastObserved = grouped.reduce((last, items, index) => items.length ? index : last, -1)

  return <ol className="deployment-phases" aria-label="서비스 작업 단계">
    {runPhases.map(({ label, Icon }, index) => {
      const items = grouped[index]
      const hasFailure = items.some(({ status }) => status === 'failed')
      const finished = items.length > 0 && items.every(({ status }) => status === 'succeeded' || status === 'skipped')
      const verified = finished && (run.status === 'succeeded' || index < lastObserved)
      const inProgress = run.status === 'running' && (lastObserved === index
        || items.some(({ status }) => status === 'running'))
      const mark = hasFailure ? stageMarks.failed
        : verified ? items.every(({ status }) => status === 'skipped') ? stageMarks.skipped : stageMarks.succeeded
          : inProgress ? stageMarks.running : waitingMark
      return <li key={label} data-tone={mark.tone}>
        <Icon size={15} aria-hidden="true" />
        <span>{label}</span>
        <ResourceMark status={mark} />
      </li>
    })}
  </ol>
}

function StopBackupResult({ run, current }: { run: Deployment; current: boolean }) {
  const backup = stopBackup(run)
  if (!backup) return null
  if (backup.status === 'failed') return <div className="deployment-failure" role="status">
    <strong>중지 전 백업 실패: {backup.reason}</strong>
    {current && <p>{stopBackupNextStep}</p>}
  </div>
  return <p className="subtle">중지 전 DB 백업 · {backup.status === 'running' ? '진행 중'
    : backup.status === 'skipped' ? '건너뜀 · ' + backup.reason
    : <>{backup.earlier ? '앞선 중지의 백업 유지' : '완료'} · <code>{backup.backupId}</code>
      {backup.at && <> · <time dateTime={backup.at}>{formatDateTimeWithSeconds(new Date(backup.at))}</time></>}</>}</p>
}

export function DeploymentRuns({ runs, registeredRevision, currentVpcId, endpoint, previousCount }: {
  endpoint: string; previousCount: number
  runs: Deployment[]; registeredRevision: string; currentVpcId?: string | null
}) {
  const [latest, ...previous] = runs
  if (!latest) return <section className="deployment-latest deployment-execution-card">
    <div className="deployment-run-line"><strong>최근 가동·중지</strong></div>
    <p className="subtle">서비스 실행 이력이 없습니다.</p>
    <details className="deployment-disclosure">
      <summary>등록된 배포 버전 <ChevronDown className="console-disclosure-chevron" size={15} aria-hidden="true" /></summary>
      <p className="deployment-revision"><code>{registeredRevision}</code></p>
    </details>
  </section>

  const stages = latestStages(latest.events)
  const noChangeCode = latest.action === 'start' ? 'already_running' : 'already_stopped'
  const noChange = latest.status === 'succeeded' && latest.events.some(({ code, status }) => code === noChangeCode && status !== 'failed')
  const failures = stages.filter(({ step, status }) => status === 'failed' && step !== 'stop_backup')
  const failedStage = failures.find(({ code }) => code === 'ansible_failed')
    ?? failures.filter(({ step }) => step !== 'deployment').at(-1) ?? failures.at(-1)
  const previousVpc = currentVpcId && latest.vpc_id && latest.vpc_id !== currentVpcId ? latest.vpc_id : undefined

  return <>
    <section className="deployment-latest deployment-execution-card" data-run-id={latest.run_id}>
      <div className="deployment-run-line">
        <span><ResourceMark status={runMarks[latest.status]} /><strong>{previousVpc ? '이전 VPC의 ' : '최근 '}{actionLabel[latest.action] ?? '가동'}</strong></span>
        <RunTime at={latest.created_at} />
      </div>
      {previousVpc && <p className="subtle">실행 대상 VPC <code>{previousVpc}</code></p>}
      {noChange ? <p role="status">{stageDetails[noChangeCode]}</p> : <RunPhases run={latest} stages={stages} />}
      <StopBackupResult run={latest} current={!previousVpc} />
      {latest.status === 'failed' && <div className="deployment-failure">
        <strong>{failedStage ? `${stageLabels[failedStage.step] ?? '배포'} 단계에서 멈췄습니다.` : '서비스 작업을 완료하지 못했습니다.'}</strong>
        <p>{stageDetails[failedStage?.code ?? ''] ?? '인프라 콘솔 로그에서 로그를 확인하세요.'}</p>
      </div>}
      <details className="deployment-disclosure">
        <summary>실행 상세 <ChevronDown className="console-disclosure-chevron" size={15} aria-hidden="true" /></summary>
        <RunDetails run={latest} registeredRevision={registeredRevision} stages={stages} />
      </details>
    </section>
    {previousCount > 0 && <DeploymentHistory latest={latest} provided={previous} count={previousCount} endpoint={endpoint} />}
  </>
}

function DeploymentHistory({ latest, provided, count, endpoint }: {
  latest: Deployment; provided: Deployment[]; count: number; endpoint: string
}) {
  const [open, setOpen] = useState(false)
  const [history, setHistory] = useState<Deployment[]>()
  const [failed, setFailed] = useState(false)
  const visible = usePageVisible()
  // Older API versions already return the full history on the first read.
  const needsHistory = !provided.length && !history
  useEffect(() => {
    if (!open || !visible || !needsHistory) return
    const controller = new AbortController()
    setFailed(false)
    void requestJson<{ stack_id: string; runs: Deployment[] }>(endpoint, '이전 실행 조회 실패', {
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]),
    }).then((result) => {
      if (controller.signal.aborted) return
      if (result.stack_id !== latest.stack_id || result.runs[0]?.run_id !== latest.run_id
        || result.runs.some((run) => run.stack_id !== latest.stack_id)) throw new Error('Deployment scope changed')
      setHistory(result.runs.slice(1))
    }).catch(() => { if (!controller.signal.aborted) setFailed(true) })
    return () => controller.abort()
  }, [endpoint, latest.stack_id, latest.run_id, open, visible, needsHistory])
  const previous = history ?? provided
  return <details className="deployment-disclosure deployment-history" onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>이전 실행 {count}건 <ChevronDown className="console-disclosure-chevron" size={15} aria-hidden="true" /></summary>
    {open && <div>
      {needsHistory && <p className="subtle">{failed ? '이전 실행을 불러오지 못했습니다. 새로고침 후 다시 열어 주세요.' : '이전 실행 조회 중'}</p>}
      {previous.map((run) => <details className="deployment-disclosure" key={run.run_id} data-run-id={run.run_id}>
        <summary><span className="deployment-history-run"><ResourceMark status={runMarks[run.status]} /><span>{actionLabel[run.action] ?? '가동'}</span><RunTime at={run.created_at} /></span>
          <ChevronDown className="console-disclosure-chevron" size={15} aria-hidden="true" /></summary>
        <RunDetails run={run} stages={latestStages(run.events)} />
      </details>)}
    </div>}
  </details>
}
