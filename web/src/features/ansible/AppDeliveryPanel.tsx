import { useEffect, useId, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ChevronDown, Clock3, LoaderCircle } from 'lucide-react'
import { ApiError, jsonPost, requestJson } from '../../api/client.ts'
import { ConfirmDialog } from '../../components/Dialog'
import { LoadingRows } from '../../components/PanelLoading'
import { StatusMark, WorkloadMark } from '../../components/visuals'
import type { Tone } from '../../components/visuals'
import { useOperationToasts } from '../../shared/operationToasts'
import { formatDateTime, formatTime } from '../../utils/time'
import { changes, labels, latestDeliveryJobs, names, progress, summary } from './appDelivery'
import type { Delivery, Job, Policy, Role } from './appDelivery'
import './appDelivery.css'

type Choice = { policy: Policy; operation: 'enable' | 'disable' | 'retry' | 'rollback' }

function Commit({ role, value }: { role: Role; value: string }) {
  const repo = role === 'web' ? 'example-fe' : 'example-be'
  return <a href={'https://github.com/Albatross-1/' + repo + '/commit/' + value}
    target="_blank" rel="noopener noreferrer" aria-label={repo + ' 커밋 ' + value.slice(0, 7)}>
    <code>{value.slice(0, 7)}</code></a>
}

export function AppDeliveryPanel({ view, stackId, busy, subtitle, onChange }: {
  view: Delivery; stackId: string; busy: boolean; subtitle?: string; onChange: (view: Delivery) => void
}) {
  const notify = useOperationToasts()
  const previous = useRef(view.history)
  const request = useRef<AbortController | null>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const [choice, setChoice] = useState<Choice>()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const locked = busy || saving || view.history.some(progress)
  const rollback = choice?.operation === 'rollback'
  const retry = choice?.operation === 'retry'
  useEffect(() => () => request.current?.abort(), [])
  useEffect(() => {
    for (const job of changes(previous.current, view.history)) {
      notify({ id: 'delivery-' + job.id, title: names[job.role] + ' ' + labels[job.status],
        subtitle, status: progress(job) ? 'pending' : job.status === 'succeeded' ? 'success' : 'error' })
    }
    previous.current = view.history
  }, [notify, subtitle, view.history])

  async function save({ policy, operation }: Choice) {
    if (request.current || locked) return
    const controller = new AbortController()
    request.current = controller
    setSaving(true)
    setError('')
    dialog.current?.close()
    try {
      const response = await requestJson<Delivery>('/api/stacks/' + encodeURIComponent(stackId) + '/ansible/releases',
        '배포 설정을 저장하지 못했습니다.', { signal: controller.signal,
          ...jsonPost({ role: policy.role, version: policy.version, operation: operation === 'retry' ? 'enable' : operation, vpc_id: view.vpc_id },
            undefined, { 'X-Albatross-Ansible': '1' }) })
      if (response.vpc_id !== view.vpc_id) throw new Error()
      if (!controller.signal.aborted) onChange(response)
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof ApiError ? err.message : '배포 설정을 다시 확인하세요.')
    } finally {
      request.current = null
      if (!controller.signal.aborted) setSaving(false)
    }
  }

  function confirm(policy: Policy, operation: Choice['operation']) {
    setChoice({ policy, operation })
    dialog.current?.showModal()
  }

  const history = latestDeliveryJobs(view.history)
  return <DeliveryCard>
    <div className="app-delivery-apps">
      {view.apps.map(app => {
        const state = summary(app, history)
        const latestJob = history.find((job) => job.role === app.role)
        const showState = Boolean(app.reason || latestJob && progress(latestJob))
        return <section className="app-delivery-app" key={app.role} aria-label={`${names[app.role]} 배포 설정`}>
          <header>
            <h4><WorkloadMark names={[app.role === 'web' ? 'NGINX' : 'FastAPI']} />{names[app.role]}</h4>
            <button type="button" className="app-follow" role="switch" aria-checked={app.enabled}
              aria-label={`${names[app.role]} 자동 배포`} disabled={locked}
              onClick={() => app.enabled ? void save({ policy: app, operation: 'disable' }) : confirm(app, 'enable')}>
              자동 배포<span aria-hidden="true" />
            </button>
          </header>
          <div className="app-delivery-versions">
            <span>최근 적용 {app.current ? <Commit role={app.role} value={app.current} /> : '—'}</span>
            {app.latest && app.latest !== app.current && <span>최신 빌드 <Commit role={app.role} value={app.latest} /></span>}
          </div>
          {showState && <p className="subtle" role="status">{state}</p>}
          <div className="app-delivery-actions">
            {app.enabled && app.reason && !['release_waiting', 'release_building', 'release_unavailable'].includes(app.reason) &&
              <button type="button" className="btn btn-outline ops-button" disabled={locked} onClick={() => confirm(app, 'retry')}>다시 시도</button>}
            {app.previous && <button type="button" className="btn btn-outline ops-button" disabled={locked}
              onClick={() => confirm(app, 'rollback')}>이전 버전으로</button>}
          </div>
        </section>
      })}
    </div>
    {error && <p className="deployment-failure" role="alert">{error}</p>}
    <DeliveryHistory jobs={history} />
    <ConfirmDialog className="console-terraform-dialog" dialog={dialog} titleId={titleId}
      title={(choice ? names[choice.policy.role] : '') + (rollback ? ' 이전 버전으로 복구할까요?' : retry ? ' 배포를 다시 시도할까요?' : ' 자동 배포를 켤까요?')}
      confirmLabel={rollback ? '복구' : retry ? '다시 시도' : '자동 배포 켜기'} disabled={locked}
      onConfirm={() => { if (choice) void save(choice) }}>
      <p><strong>{subtitle}</strong> · {view.vpc_id}</p>
      <p>{rollback ? '자동 배포를 끄고 ' + choice?.policy.previous?.slice(0, 7) + ' 버전으로 되돌립니다.'
        : '가동 중인 서버에 main의 최신 빌드를 적용합니다. 다음 빌드도 자동으로 배포합니다.'}</p>
      {choice?.policy.role === 'api' && <p>FastAPI를 한 대씩 재시작합니다. DB 구조 변경은 자동 적용하지 않습니다.</p>}
    </ConfirmDialog>
  </DeliveryCard>
}

const jobTones = { queued: 'muted', running: 'blue', succeeded: 'good', failed: 'bad' } satisfies Record<Job['status'], Tone>
const dayInKst = new Intl.DateTimeFormat('ko-KR', { month: '2-digit', day: '2-digit', timeZone: 'Asia/Seoul' })

function DeliveryCard({ children, reserve = true }: { children: ReactNode; reserve?: boolean }) {
  const headingId = useId()
  return <section className={`deployment-latest app-delivery${reserve ? ' app-delivery-reserved' : ''}`} aria-labelledby={headingId}>
    <h3 id={headingId}>CI/CD 설정</h3>
    {children}
  </section>
}

export function DeliveryPlaceholder({ pending, message }: { pending: boolean; message: string }) {
  return <DeliveryCard reserve={pending}>
    {pending ? <div className="app-delivery-placeholder" aria-busy="true"><LoadingRows label="CI/CD 설정 조회 중" count={2} /></div>
      : <p className="subtle" role="status">{message}</p>}
  </DeliveryCard>
}

function DeliveryHistory({ jobs }: { jobs: Job[] }) {
  return <details className="deployment-disclosure app-delivery-history">
    <summary><span>최근 배포 기록{jobs.length > 0 && <small> {jobs.length}건</small>}</span>
      <ChevronDown className="console-disclosure-chevron" size={15} aria-hidden="true" />
    </summary>
    {jobs.length ? <table aria-label="최근 앱 배포 기록">
      <thead><tr><th scope="col">시각 (KST)</th><th scope="col">서비스</th><th scope="col">버전</th><th scope="col">상태</th></tr></thead>
      <tbody>{jobs.map(job => {
        const at = Date.parse(job.updated)
        const label = labels[job.status]
        const icon = job.status === 'running' ? LoaderCircle : job.status === 'queued' ? Clock3 : undefined
        return <tr key={job.id}>
          <td>{Number.isFinite(at) ? <time className="mono" dateTime={job.updated} title={`${formatDateTime(at)} KST`}>
            <span>{dayInKst.format(at)}</span><span>{formatTime(at)}</span>
          </time> : '—'}</td>
          <td>{names[job.role]}</td><td><Commit role={job.role} value={job.revision} /></td>
          <td><span className="app-delivery-job-status" title={label}><StatusMark tone={jobTones[job.status]} icon={icon} /><span className="app-delivery-status-text">{label}</span></span></td>
        </tr>
      })}</tbody>
    </table> : <p className="app-delivery-empty subtle">아직 앱 배포 기록이 없습니다.</p>}
  </details>
}
