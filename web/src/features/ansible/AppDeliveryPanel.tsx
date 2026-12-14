import { useEffect, useId, useRef, useState } from 'react'
import { ApiError, jsonPost, requestJson } from '../../api/client.ts'
import { ConfirmDialog } from '../../components/Dialog'
import { useOperationToasts } from '../../shared/operationToasts'
import { formatDateTime } from '../../utils/time'
import { changes, labels, names, progress, summary } from './appDelivery'
import type { Delivery, Policy, Role } from './appDelivery'
import './appDelivery.css'

type Choice = { policy: Policy; operation: 'enable' | 'disable' | 'rollback' }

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
          ...jsonPost({ role: policy.role, version: policy.version, operation, vpc_id: view.vpc_id },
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

  return <div className="app-delivery">
    <strong>GitHub 자동 배포</strong>
    {view.apps.map(app => <div className="app-delivery-row" key={app.role}>
      <button type="button" className="app-follow" role="switch" aria-checked={app.enabled}
        aria-label={names[app.role] + ' 자동 배포'} disabled={locked}
        onClick={() => app.enabled ? void save({ policy: app, operation: 'disable' }) : confirm(app, 'enable')}>
        <span aria-hidden="true" />{names[app.role]}
      </button>
      <span>{summary(app, view.history)}</span>
      {app.current && <span>최근 적용 <Commit role={app.role} value={app.current} /></span>}
      {app.latest && app.latest !== app.current && <span>빌드 <Commit role={app.role} value={app.latest} /></span>}
      {app.enabled && app.reason && !['release_waiting', 'release_building', 'release_unavailable'].includes(app.reason) &&
        <button type="button" className="btn btn-outline" disabled={locked} onClick={() => confirm(app, 'enable')}>다시 시도</button>}
      {app.previous && <button type="button" className="btn btn-outline" disabled={locked}
        onClick={() => confirm(app, 'rollback')}>이전 버전으로</button>}
    </div>)}
    {error && <p role="alert">{error}</p>}
    {view.history.length > 0 && <details><summary>최근 배포 기록</summary>
      {view.history.map(job => <div key={job.id} className="app-delivery-row">
        <time dateTime={job.updated}>{formatDateTime(Date.parse(job.updated))} KST</time>
        {names[job.role]} <Commit role={job.role} value={job.revision} />
        <strong>{labels[job.status]}</strong>
      </div>)}
    </details>}
    <ConfirmDialog className="console-terraform-dialog" dialog={dialog} titleId={titleId}
      title={(choice ? names[choice.policy.role] : '') + (rollback ? ' 이전 버전으로 복구할까요?' : ' 자동 배포를 켤까요?')}
      confirmLabel={rollback ? '복구' : '자동 배포 켜기'} disabled={locked}
      onConfirm={() => { if (choice) void save(choice) }}>
      <p><strong>{subtitle}</strong> · {view.vpc_id}</p>
      <p>{rollback ? '자동 배포를 끄고 ' + choice?.policy.previous?.slice(0, 7) + ' 버전으로 되돌립니다.'
        : '가동 중인 서버에 main의 최신 빌드를 적용합니다. 다음 빌드도 자동으로 배포합니다.'}</p>
      {choice?.policy.role === 'api' && <p>FastAPI를 한 대씩 재시작합니다. DB 구조 변경은 자동 적용하지 않습니다.</p>}
    </ConfirmDialog>
  </div>
}
