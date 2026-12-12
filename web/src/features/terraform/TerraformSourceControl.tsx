import { Dialog } from '../../components/Dialog'
import { FilePlus2, Save, X } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { ResourceMark } from '../../components/visuals'
import type { ManagedStack } from '../stacks/stackScope'
import { putTerraform, readTerraform, TerraformRequestError } from './terraformActionApi'
import { TerraformConfigurationSelect } from './TerraformConfigurationSelect'
import { activeConfiguration } from './terraformPlanState'
import type { TerraformConfigurations } from './terraformPlanState'
import { validTerraformSourcePath } from './terraformSourceFiles'
import type { TerraformFileDraft, TerraformSourceFile } from './terraformSourceFiles'
import { TerraformSourceWorkspace } from './TerraformSourceWorkspace'

type TerraformSource = {
  configuration_id: string; status: 'ready' | 'empty' | 'unavailable'; files: TerraformSourceFile[]
  writable: boolean; error: string | null
}

function requestMessage(error: unknown, fallback: string) {
  return error instanceof TerraformRequestError ? error.message : fallback
}

export function TerraformSourceControl({ stack, active }: { stack: ManagedStack; active: boolean }) {
  const root = '/api/stacks/' + encodeURIComponent(stack.stack_id) + '/terraform'
  const titleId = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const saveRequest = useRef<AbortController | null>(null)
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
  const [newFile, setNewFile] = useState<TerraformFileDraft>()
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [saved, setSaved] = useState('')
  const hasDraft = Object.keys(draft).length > 0 || Boolean(newFile)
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
      if (!controller.signal.aborted) setCatalogError(requestMessage(error, 'Terraform 구성 목록을 불러오지 못했습니다.'))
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
      if (!controller.signal.aborted) setSourceError(requestMessage(error, 'Terraform 원본을 불러오지 못했습니다.'))
    })
    return () => controller.abort()
  }, [active, configurationId, configurationQuery, open, reload, root])

  useEffect(() => {
    if (!active) {
      saveRequest.current?.abort()
      dialog.current?.close()
    }
  }, [active])
  useEffect(() => () => saveRequest.current?.abort(), [])

  function loadSource() {
    setSource(undefined)
    setSourceError('')
    setPath(undefined)
    setDraft({})
    setNewFile(undefined)
    setSaveError('')
    setSaved('')
    setReload((previous) => previous + 1)
  }

  function switchConfiguration(id: string) {
    setPendingConfiguration(undefined)
    setConfigurationId(id)
    loadSource()
  }

  const selected = source?.files.find((file) => file.path === path)
  const canRead = source?.status === 'ready' || source?.status === 'empty'
  const writable = canRead && source.writable === true
  const newPath = newFile?.path.trim()
  const newPathError = newPath && (!validTerraformSourcePath(newPath)
    ? '구성 폴더 안의 .tf 또는 .tf.json 파일 경로를 입력하세요.'
    : source?.files.some((file) => file.path === newPath) ? '이미 같은 경로에 파일이 있습니다.' : '')
  const change = newFile && writable && newPath && !newPathError
    ? { path: newPath, content: newFile.content, create: true }
    : !newFile && writable && selected?.editable && Object.hasOwn(draft, selected.path)
      ? { path: selected.path, content: draft[selected.path], create: false }
      : undefined

  async function save() {
    if (!change || source?.configuration_id !== configurationId || !active || !open || pendingConfiguration || saveRequest.current) return
    const controller = new AbortController()
    saveRequest.current = controller
    setSaving(true)
    setSaveError('')
    setSaved('')
    try {
      const result = await putTerraform<TerraformSource>(root + '/source', { configuration_id: configurationId, ...change }, controller.signal)
      if (controller.signal.aborted) return
      if (result.configuration_id !== configurationId || result.status !== 'ready' || !Array.isArray(result.files)
        || !result.files.some((file) => file.path === change.path)) {
        setSaveError('저장 응답을 확인하지 못했습니다. 같은 구성의 원본을 확인하세요.')
        return
      }
      setSource(result)
      setPath(change.path)
      setNewFile(undefined)
      setDraft((previous) => {
        const next = { ...previous }
        delete next[change.path]
        return next
      })
      setSaved(change.path)
    } catch (error) {
      if (!controller.signal.aborted) setSaveError(requestMessage(error, '파일을 저장하지 못했습니다. 다시 시도하세요.'))
    } finally {
      if (saveRequest.current === controller) {
        saveRequest.current = null
        setSaving(false)
      }
    }
  }

  function edit(original: TerraformSourceFile, value: string) {
    if (!writable || !original.editable || saving) return
    setSaveError('')
    setSaved('')
    setDraft((previous) => {
      const next = { ...previous }
      if (value === original.content.replaceAll('\r\n', '\n')) delete next[original.path]
      else next[original.path] = value
      return next
    })
  }

  function changeNewFile(file?: TerraformFileDraft) {
    setSaveError('')
    setSaved('')
    setNewFile(file)
  }

  const loading = !catalog && !catalogError ? 'Terraform 구성 불러오는 중'
    : configurationId && !source && !sourceError ? '원본 파일 불러오는 중' : ''
  const indicator = saving ? '파일 저장 중' : loading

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
    <Dialog ref={dialog} className="console-source-dialog" aria-labelledby={titleId}
      dismissBlocked={saving}
      onClose={() => {
        setOpen(false)
        if (active) trigger.current?.focus({ preventScroll: true })
      }}>
      <header className="console-source-header">
        <div><h2 id={titleId}>Terraform 파일</h2><p className="subtle">{stack.display_name} · {stack.project} · {stack.region}</p></div>
        <button type="button" className="console-close" aria-label="Terraform 파일 닫기" autoFocus disabled={saving}
          onClick={() => dialog.current?.close()}><X size={19} aria-hidden="true" /></button>
      </header>
      <div className="console-source-body" aria-busy={saving}>
        {catalog && <TerraformConfigurationSelect configurations={catalog.configurations} value={pendingConfiguration ?? configurationId}
          disabled={saving} onChange={(id) => {
            if (id === configurationId) setPendingConfiguration(undefined)
            else if (hasDraft) setPendingConfiguration(id)
            else switchConfiguration(id)
          }} />}
        {pendingConfiguration && <div className="console-source-switch">
          <p role="status">구성을 바꾸면 저장하지 않은 편집 내용이 지워집니다.</p>
          <div className="inventory-actions">
            <button type="button" className="btn btn-outline ops-button" onClick={() => setPendingConfiguration(undefined)}>취소</button>
            <button type="button" className="btn btn-solid ops-button" onClick={() => switchConfiguration(pendingConfiguration)}>구성 바꾸기</button>
          </div>
        </div>}
        {catalogError && <p role="alert">{catalogError}</p>}
        {(sourceError || source?.error) && <p role="alert">{sourceError || source?.error}</p>}
        {source?.status === 'unavailable' && !source.error && <p>Terraform 원본을 불러올 수 없습니다.</p>}
        {!pendingConfiguration && canRead && <>
          {!writable && <p className="subtle">이 구성은 읽기 전용입니다.</p>}
          <TerraformSourceWorkspace files={source.files} selected={selected} draft={draft}
            onSelect={(filePath) => { setPath(filePath); setSaveError(''); setSaved('') }} onEdit={edit}
            newFile={newFile} onNewFileChange={changeNewFile} saving={saving} writable={writable} />
        </>}
        {!pendingConfiguration && newPathError && <p role="status">{newPathError}</p>}
        {!pendingConfiguration && saveError && <p role="alert">{saveError}</p>}
        {!pendingConfiguration && <div className="console-source-toolbar">
          <span role="status">{indicator
            ? <><ResourceMark status={{ label: indicator, tone: 'blue' }} /><span className="visually-hidden">{indicator}</span></>
            : saved && <><code>{saved}</code> 저장 완료. 인프라 구성에서 같은 구성의 계획을 확인하세요.</>}</span>
          <div className="inventory-actions">
            {catalogError && <button type="button" className="btn btn-outline ops-button" onClick={() => {
              setCatalogError('')
              setCatalogRetry((previous) => previous + 1)
            }}>구성 다시 불러오기</button>}
            {(source || sourceError) && !newFile && <button type="button" className="btn btn-outline ops-button"
              disabled={saving} onClick={loadSource}>{hasDraft ? '초안 버리고 원본 다시 불러오기' : '원본 다시 불러오기'}</button>}
            {writable && !newFile && <button type="button" className="btn btn-outline ops-button" disabled={saving}
              onClick={() => changeNewFile({ path: '', content: '' })}><FilePlus2 size={16} aria-hidden="true" /> 파일 추가</button>}
            {newFile && <button type="button" className="btn btn-outline ops-button" disabled={saving}
              onClick={() => changeNewFile(undefined)}>추가 취소</button>}
            {writable && (newFile || selected?.editable) && <button type="button" className="btn btn-solid ops-button"
              disabled={!change || saving} onClick={() => void save()}><Save size={16} aria-hidden="true" /> 저장</button>}
          </div>
        </div>}
      </div>
    </Dialog>
  </>
}
