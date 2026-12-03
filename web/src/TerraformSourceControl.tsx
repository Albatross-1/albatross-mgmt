import { FileCode2, X } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { ResourceMark } from './visuals'
import type { ManagedStack } from './stackScope'
import { postTerraform, readTerraform, TerraformRequestError } from './terraformActionApi'
import { TerraformConfigurationSelect } from './TerraformConfigurationSelect'
import { activeConfiguration } from './terraformPlanState'
import type { TerraformConfigurations } from './terraformPlanState'
import { isEditableTerraformSource, TerraformSourceWorkspace } from './TerraformSourceWorkspace'
import type { TerraformSourceFile } from './TerraformSourceWorkspace'
import { formatTime } from './time'

type TerraformSource = {
  configuration_id: string; status: 'ready' | 'empty' | 'unavailable'; revision: string | null; files: TerraformSourceFile[]
  preview_enabled: boolean; error: string | null
}

type SourceDiagnostic = {
  severity: 'error' | 'warning'; summary: string; detail: string
  file: string | null; line: number | null; column: number | null
}

type SourcePlan = {
  configuration_id: string; plan_id: string; status: 'planning' | 'ready' | 'failed'; mode: 'isolated_preview'
  stdout: string; stderr: string; diagnostics: SourceDiagnostic[]; error: string | null; expires_at: string | null
}

function requestMessage(error: unknown) {
  if (error instanceof TerraformRequestError) {
    if (error.status === 410) return 'Plan이 만료됐습니다. 다시 실행하세요.'
    return error.message
  }
  return 'Terraform 응답을 불러오지 못했습니다. 다시 시도하세요.'
}

function PlanOutput({ result }: { result: SourcePlan }) {
  const { diagnostics, stdout, stderr } = result
  const expiry = result.expires_at ? Date.parse(result.expires_at) : NaN
  return <section className="console-source-output" aria-label="Terraform Plan 결과">
    <h3>Plan 결과</h3>
    {result.error && <p role="alert">{result.error}</p>}
    {diagnostics.length > 0 && <ul className="console-source-diagnostics">
      {diagnostics.map(({ severity, summary, detail, file, line, column }, index) => <li key={index}>
        <p><strong>{severity === 'error' ? '오류' : '경고'} · {summary}</strong></p>
        {file && <p><bdi className="mono">{[file, line, column].filter((part) => part !== null).join(':')}</bdi></p>}
        {detail && <p className="console-source-diagnostic-detail">{detail}</p>}
      </li>)}
    </ul>}
    {stdout && <><h4>stdout</h4><pre dir="ltr" tabIndex={0} aria-label="Terraform stdout">{stdout}</pre></>}
    {stderr && <><h4>stderr</h4><pre dir="ltr" tabIndex={0} aria-label="Terraform stderr">{stderr}</pre></>}
    {result.status !== 'planning' && Number.isFinite(expiry) && <p className="subtle">결과 보관 기한{' '}
      <time dateTime={result.expires_at ?? undefined}>{formatTime(expiry)} KST</time></p>}
  </section>
}

export function TerraformSourceControl({ stack, active }: { stack: ManagedStack; active: boolean }) {
  const root = '/api/stacks/' + encodeURIComponent(stack.stack_id) + '/terraform'
  const titleId = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const planRequest = useRef<AbortController | null>(null)
  const planGeneration = useRef(0)
  const [open, setOpen] = useState(false)
  const [catalog, setCatalog] = useState<TerraformConfigurations>()
  const [catalogError, setCatalogError] = useState('')
  const [catalogRetry, setCatalogRetry] = useState(0)
  const [configurationId, setConfigurationId] = useState('')
  const [pendingConfiguration, setPendingConfiguration] = useState<string>()
  const [source, setSource] = useState<TerraformSource>()
  const [sourceError, setSourceError] = useState('')
  const [reload, setReload] = useState(0)
  const [path, setPath] = useState<string>()
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [submitting, setSubmitting] = useState(false)
  const [plan, setPlan] = useState<SourcePlan>()
  const [planError, setPlanError] = useState('')
  const planId = plan?.status === 'planning' ? plan.plan_id : undefined
  const hasDraft = Object.keys(draft).length > 0
  const hasEditableFiles = source?.files.some(isEditableTerraformSource)
  const configurationQuery = '?' + new URLSearchParams({ configuration_id: configurationId })

  useEffect(() => {
    if (!open || !active) return
    const controller = new AbortController()
    void readTerraform<TerraformConfigurations>(root + '/configurations', { signal: controller.signal }).then((result) => {
      if (controller.signal.aborted) return
      const initial = activeConfiguration(result)
      if (!initial) throw new Error('Invalid configuration list')
      setCatalog(result)
      setConfigurationId(initial)
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setCatalogError(requestMessage(error))
    })
    return () => controller.abort()
  }, [active, catalogRetry, open, root])

  useEffect(() => {
    if (!open || !active || !configurationId) return
    const controller = new AbortController()
    void readTerraform<TerraformSource>(root + '/source' + configurationQuery, { signal: controller.signal }).then((result) => {
      if (controller.signal.aborted) return
      if (result.configuration_id !== configurationId) {
        setSourceError('선택한 구성의 원본을 확인하지 못했습니다.')
        return
      }
      if (!['ready', 'empty', 'unavailable'].includes(result.status) || !Array.isArray(result.files)) throw new Error('Invalid source response')
      setSource(result)
      setPath(result.files[0]?.path)
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setSourceError(requestMessage(error))
    })
    return () => controller.abort()
  }, [active, configurationId, configurationQuery, open, reload, root])

  useEffect(() => {
    if (!open || !active || !configurationId || !planId) return
    const controller = new AbortController()
    const requestedId = planId
    const generation = planGeneration.current
    const outdated = () => controller.signal.aborted || generation !== planGeneration.current
    let timer: number | undefined
    async function poll() {
      if (outdated()) return
      try {
        const result = await readTerraform<SourcePlan>(root + '/source/plans/' + encodeURIComponent(requestedId) + configurationQuery,
          { signal: controller.signal })
        if (outdated()) return
        if (result.configuration_id !== configurationId || result.plan_id !== requestedId || result.mode !== 'isolated_preview') {
          setPlan(undefined)
          setPlanError('요청한 Plan과 응답이 일치하지 않습니다. 다시 실행하세요.')
          return
        }
        setPlan(result)
        setPlanError('')
        if (result.status === 'planning') timer = window.setTimeout(poll, 1000)
      } catch (error) {
        if (outdated()) return
        setPlanError(requestMessage(error))
        if (error instanceof TerraformRequestError && [401, 403, 404, 409, 410].includes(error.status)) setPlan(undefined)
        else timer = window.setTimeout(poll, 1500)
      }
    }
    timer = window.setTimeout(poll, 500)
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [active, configurationId, configurationQuery, open, planId, root])

  useEffect(() => { if (!active) dialog.current?.close() }, [active])
  useEffect(() => () => planRequest.current?.abort(), [])

  function clearPlan() {
    planGeneration.current++
    planRequest.current?.abort()
    planRequest.current = null
    setSubmitting(false)
    setPlan(undefined)
    setPlanError('')
  }

  function loadSource() {
    clearPlan()
    setSource(undefined)
    setSourceError('')
    setPath(undefined)
    setDraft({})
    setReload((previous) => previous + 1)
  }

  function switchConfiguration(id: string) {
    setPendingConfiguration(undefined)
    setConfigurationId(id)
    loadSource()
  }

  async function preview() {
    if (!source?.revision || source.configuration_id !== configurationId || !source.preview_enabled
      || !hasEditableFiles || !open || !active || planId || planRequest.current || pendingConfiguration) return
    const controller = new AbortController()
    planRequest.current = controller
    setPlan(undefined)
    setPlanError('')
    setSubmitting(true)
    const files = source.files.filter((file) => isEditableTerraformSource(file) && Object.hasOwn(draft, file.path))
      .map(({ path }) => ({ path, content: draft[path] }))
    try {
      const result = await postTerraform<SourcePlan>(root + '/source/plans',
        { configuration_id: configurationId, revision: source.revision, files }, controller.signal)
      if (controller.signal.aborted) return
      if (result.configuration_id !== configurationId || !result.plan_id || result.mode !== 'isolated_preview') {
        setPlanError('선택한 구성과 Plan 응답이 일치하지 않습니다. 다시 실행하세요.')
        return
      }
      setPlan(result)
    } catch (error) {
      if (!controller.signal.aborted) setPlanError(requestMessage(error))
    } finally {
      if (planRequest.current === controller) {
        planRequest.current = null
        setSubmitting(false)
      }
    }
  }

  function edit(original: TerraformSourceFile, value: string) {
    if (!isEditableTerraformSource(original)) return
    clearPlan()
    setDraft((previous) => {
      const next = { ...previous }
      if (value === original.content.replaceAll('\r\n', '\n')) delete next[original.path]
      else next[original.path] = value
      return next
    })
  }

  const selected = source?.files.find((file) => file.path === path)
  const catalogLoading = !catalog && !catalogError
  const loading = Boolean(configurationId && !source && !sourceError)
  const planning = submitting || Boolean(planId)
  const indicator = catalogLoading ? 'Terraform 구성 불러오는 중' : loading ? '원본 파일 불러오는 중' : planning ? 'Plan 실행 중' : ''

  return <>
    <button ref={trigger} type="button" className="btn btn-outline ops-button" aria-haspopup="dialog" onClick={() => {
      setCatalog(undefined)
      setCatalogError('')
      setConfigurationId('')
      setPendingConfiguration(undefined)
      loadSource()
      setOpen(true)
      dialog.current?.showModal()
    }}>Terraform 파일</button>
    <dialog ref={dialog} className="console-source-dialog" aria-labelledby={titleId} onClose={() => {
      setOpen(false)
      clearPlan()
      if (active) trigger.current?.focus({ preventScroll: true })
    }}>
      <header className="console-source-header">
        <div><h2 id={titleId}>Terraform 파일</h2><p className="subtle">{stack.display_name} · {stack.project} · {stack.region}</p></div>
        <button type="button" className="console-close" aria-label="Terraform 파일 닫기" autoFocus onClick={() => dialog.current?.close()}>
          <X size={19} aria-hidden="true" />
        </button>
      </header>
      <div className="console-source-body">
        {catalog && <TerraformConfigurationSelect configurations={catalog.configurations} value={pendingConfiguration ?? configurationId}
          onChange={(id) => {
            if (id === configurationId) setPendingConfiguration(undefined)
            else if (hasDraft) setPendingConfiguration(id)
            else switchConfiguration(id)
          }} />}
        {pendingConfiguration && <div className="console-source-switch">
          <p role="status">구성을 바꾸면 현재 초안과 Plan 결과가 지워집니다.</p>
          <div className="inventory-actions">
            <button type="button" className="btn btn-outline ops-button" onClick={() => setPendingConfiguration(undefined)}>취소</button>
            <button type="button" className="btn btn-solid ops-button" onClick={() => switchConfiguration(pendingConfiguration)}>구성 바꾸기</button>
          </div>
        </div>}
        {catalogError && <p role="alert">{catalogError}</p>}
        {(sourceError || source?.error) && <p role="alert">{sourceError || source?.error}</p>}
        {source?.status === 'empty' && !source.error && <p>등록된 Terraform 원본 파일이 없습니다.</p>}
        {source?.status === 'unavailable' && !source.error && <p>Terraform 원본을 불러올 수 없습니다.</p>}
        {!pendingConfiguration && source?.status === 'ready' && <>
          <TerraformSourceWorkspace files={source.files} selected={selected} draft={draft} onSelect={setPath} onEdit={edit} />
          <p className="subtle">격리 Plan은 테스트 데이터를 사용합니다. ‘인프라 구성’에서는 등록된 원본으로 운영 Plan을 실행합니다.</p>
          {!source.preview_enabled && !source.error && <p>이 구성에서는 초안 Plan을 실행할 수 없습니다.</p>}
        </>}
        {!pendingConfiguration && <div className="console-source-toolbar">
          <span role="status">{indicator && <><ResourceMark status={{ label: indicator, tone: 'blue' }} /><span className="visually-hidden">{indicator}</span></>}
            {plan?.status === 'ready' && 'Plan 완료'}{plan?.status === 'failed' && 'Plan 실패'}</span>
          <div className="inventory-actions">
            {catalogError && <button type="button" className="btn btn-outline ops-button" onClick={() => {
              setCatalogError('')
              setCatalogRetry((previous) => previous + 1)
            }}>구성 다시 불러오기</button>}
            {(source || sourceError) && <button type="button" className="btn btn-outline ops-button" onClick={loadSource}>
              {hasDraft ? '초안 버리고 원본 다시 불러오기' : '원본 다시 불러오기'}
            </button>}
            {source?.status === 'ready' && hasEditableFiles && <button type="button" className="btn btn-solid ops-button"
              disabled={!source.revision || !source.preview_enabled || planning} onClick={() => void preview()}>
              <FileCode2 size={16} aria-hidden="true" /> Plan 실행
            </button>}
          </div>
        </div>}
        {!pendingConfiguration && planError && <p role="alert">{planError}</p>}
        {!pendingConfiguration && plan && (plan.status !== 'planning' || plan.stdout || plan.stderr || plan.diagnostics.length > 0) && <PlanOutput result={plan} />}
      </div>
    </dialog>
  </>
}
