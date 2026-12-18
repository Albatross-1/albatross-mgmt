import { Dialog } from '../../components/Dialog' /* Terraform 소스에 필요한 Dialog 모듈을 불러온다 */
import { FilePlus2, FolderPlus, Save, X } from 'lucide-react' /* Terraform 소스에 쓸 아이콘을 선택한다 */
import { useEffect, useId, useRef, useState } from 'react' /* Terraform 소스에 필요한 React 기능을 불러온다 */
import { ResourceMark } from '../../components/visuals' /* Terraform 소스에 필요한 visuals 모듈을 불러온다 */
import type { ManagedStack } from '../stacks/stackScope' /* stackScope에서 타입 정보만 가져온다 */
import { postTerraform, putTerraform, readTerraform, TerraformRequestError } from './terraformActionApi' /* Terraform 소스에 필요한 terraformActionApi 모듈을 불러온다 */
import { TerraformRootForm } from './TerraformRootForm'
import { TerraformConfigurationSelect } from './TerraformConfigurationSelect' /* Terraform 소스에 필요한 TerraformConfigurationSelect 모듈을 불러온다 */
import { activeConfiguration } from './terraformPlanState' /* Terraform 소스에 필요한 terraformPlanState 모듈을 불러온다 */
import type { TerraformConfigurations } from './terraformPlanState' /* terraformPlanState에서 타입 정보만 가져온다 */
import { newEntryError, parentPath } from './terraformSourceFiles' /* Terraform 소스에 필요한 terraformSourceFiles 모듈을 불러온다 */
import type { TerraformFileDraft, TerraformSourceFile } from './terraformSourceFiles' /* terraformSourceFiles에서 타입 정보만 가져온다 */
import { TerraformSourceWorkspace } from './TerraformSourceWorkspace' /* Terraform 소스에 필요한 TerraformSourceWorkspace 모듈을 불러온다 */

type TerraformSource = { /* Terraform 소스에서 사용할 TerraformSource 타입을 정의한다 */
  configuration_id: string; status: 'ready' | 'empty' | 'unavailable'; files: TerraformSourceFile[] /* 구성 ID 항목에 대응하는 값을 지정한다 */
  directories?: string[]; writable: boolean; error: string | null /* writable 항목에 대응하는 값을 지정한다 */
} /* TerraformSource의 처리 범위를 닫는다 */

function requestMessage(error: unknown, fallback: string) { /* 오류, fallback을 받아 Terraform 소스의 requestMessage 작업을 처리한다 */
  return error instanceof TerraformRequestError ? error.message : fallback /* Terraform 소스 처리 결과를 호출부에 반환한다 */
} /* requestMessage의 처리 범위를 닫는다 */

export function TerraformSourceControl({ stack, active }: { stack: ManagedStack; active: boolean }) { /* Terraform 소스의 TerraformSourceControl을 화면에 구성한다 */
  const pending = stack.vpc_mode === 'pending'
  const root = '/api/stacks/' + encodeURIComponent(stack.stack_id) + '/terraform' /* 루트를 현재 값에 맞춰 구성한다 */
  const titleId = useId() /* Terraform 소스에서 제목 ID를 관리할 훅을 호출한다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */
  const trigger = useRef<HTMLButtonElement>(null) /* 렌더링 사이에 계기를 보관할 참조를 만든다 */
  const saveRequest = useRef<AbortController | null>(null) /* 렌더링 사이에 saveRequest을 보관할 참조를 만든다 */
  const [open, setOpen] = useState(false) /* 열림 여부를 화면 상태로 두고 갱신 함수를 받는다 */
  const [catalog, setCatalog] = useState<TerraformConfigurations>() /* 카탈로그를 화면 상태로 두고 갱신 함수를 받는다 */
  const [creatingRoot, setCreatingRoot] = useState(false)
  const [catalogError, setCatalogError] = useState('') /* 카탈로그 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const [catalogRetry, setCatalogRetry] = useState(0) /* catalogRetry를 화면 상태로 두고 갱신 함수를 받는다 */
  const [configurationId, setConfigurationId] = useState('') /* 구성 ID를 화면 상태로 두고 갱신 함수를 받는다 */
  const [pendingConfiguration, setPendingConfiguration] = useState<string>() /* 대기 중인 구성을 화면 상태로 두고 갱신 함수를 받는다 */
  const [source, setSource] = useState<TerraformSource>() /* 원본을 화면 상태로 두고 갱신 함수를 받는다 */
  const [sourceError, setSourceError] = useState('') /* 원본 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const [reload, setReload] = useState(0) /* reload를 화면 상태로 두고 갱신 함수를 받는다 */
  const [path, setPath] = useState<string>() /* 경로를 화면 상태로 두고 갱신 함수를 받는다 */
  const [draft, setDraft] = useState<Record<string, string>>({}) /* draft을 화면 상태로 두고 갱신 함수를 받는다 */
  const [newFile, setNewFile] = useState<TerraformFileDraft>() /* 신규 파일을 화면 상태로 두고 갱신 함수를 받는다 */
  const [saving, setSaving] = useState(false) /* saving을 화면 상태로 두고 갱신 함수를 받는다 */
  const [saveError, setSaveError] = useState('') /* saveError을 화면 상태로 두고 갱신 함수를 받는다 */
  const [saved, setSaved] = useState('') /* 저장된을 화면 상태로 두고 갱신 함수를 받는다 */
  const hasDraft = Object.keys(draft).length > 0 || Boolean(newFile) /* hasDraft 값을 결정할 조건을 비교한다 */
  const configurationQuery = '?' + new URLSearchParams({ configuration_id: configurationId }) /* Terraform 소스의 구성 조회를 정한다 */

  useEffect(() => { /* Terraform 소스 상태와 외부 동작을 동기화한다 */
    if (!open || !active) return /* 열림 여부 조건이 성립하지 않는 경우를 처리한다 */
    const controller = new AbortController() /* Terraform 소스 요청을 취소할 제어 객체를 만든다 */
    void readTerraform<TerraformConfigurations>(root + '/configurations', { signal: controller.signal }).then((result) => { /* Terraform 소스 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
      if (controller.signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
      // 첫 폴더는 목록이 비어 있어도 만들 수 있다.
      const empty = pending && result.active_configuration_id === null && Array.isArray(result.configurations)
        && result.configurations.length === 0
      const initial = empty ? '' : activeConfiguration(result, undefined, pending) /* activeConfiguration 호출 결과를 초기 값으로 사용한다 */
      if (initial === undefined) throw new Error('Invalid configuration list') /* 초기 조건이 성립하지 않는 경우를 처리한다 */
      setCatalog(result) /* 카탈로그를 새 상태로 갱신한다 */
      setConfigurationId(initial) /* 구성 ID를 새 상태로 갱신한다 */
    }).catch((error: unknown) => { /* Terraform 소스 비동기 요청이 실패한 경우를 처리한다 */
      if (!controller.signal.aborted) setCatalogError(requestMessage(error, 'Terraform 구성 목록을 불러오지 못했습니다.')) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    }) /* TerraformSourceControl의 처리 범위를 닫는다 */
    return () => controller.abort() /* 이전 Terraform 소스 요청을 중단한다 */
  }, [active, catalogRetry, open, pending, root]) /* Terraform 소스에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* Terraform 소스 상태와 외부 동작을 동기화한다 */
    if (!open || !active || !configurationId) return /* 열림 여부 조건이 성립하지 않는 경우를 처리한다 */
    const controller = new AbortController() /* Terraform 소스 요청을 취소할 제어 객체를 만든다 */
    void readTerraform<TerraformSource>(root + '/source' + configurationQuery, { signal: controller.signal }).then((result) => { /* Terraform 소스 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
      if (controller.signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
      if (result.configuration_id !== configurationId) { /* result.configuration_id 값이 비교 기준과 일치하는지 확인한다 */
        setSourceError('선택한 구성의 원본을 확인하지 못했습니다.') /* 원본 오류를 새 상태로 갱신한다 */
        return /* Terraform 소스 처리를 여기서 끝낸다 */
      } /* TerraformSourceControl의 처리 범위를 닫는다 */
      if (!['ready', 'empty', 'unavailable'].includes(result.status) || !Array.isArray(result.files)
        || (result.directories !== undefined && !Array.isArray(result.directories))) throw new Error('Invalid source response') /* 준비 여부 조건이 성립하지 않는 경우를 처리한다 */
      setSource(result) /* 원본을 새 상태로 갱신한다 */
      setPath((result.files.find(file => !file.path.includes('/')) ?? result.files[0])?.path) /* 경로를 새 상태로 갱신한다 */
    }).catch((error: unknown) => { /* Terraform 소스 비동기 요청이 실패한 경우를 처리한다 */
      if (!controller.signal.aborted) setSourceError(requestMessage(error, 'Terraform 원본을 불러오지 못했습니다.')) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    }) /* TerraformSourceControl의 처리 범위를 닫는다 */
    return () => controller.abort() /* 이전 Terraform 소스 요청을 중단한다 */
  }, [active, configurationId, configurationQuery, open, reload, root]) /* Terraform 소스에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* Terraform 소스 상태와 외부 동작을 동기화한다 */
    if (!active) { /* 활성 조건이 성립하지 않는 경우를 처리한다 */
      saveRequest.current?.abort() /* 이전 Terraform 소스 요청을 중단한다 */
      dialog.current?.close() /* 대화상자를 TerraformSourceControl 처리에 사용한다 */
    } /* TerraformSourceControl의 처리 범위를 닫는다 */
  }, [active]) /* Terraform 소스에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  useEffect(() => () => saveRequest.current?.abort(), []) /* Terraform 소스 상태와 외부 동작을 동기화한다 */

  function loadSource() { /* Terraform 소스에서 원본을 불러온다 */
    setSource(undefined) /* 원본을 새 상태로 갱신한다 */
    setSourceError('') /* 원본 오류를 새 상태로 갱신한다 */
    setPath(undefined) /* 경로를 새 상태로 갱신한다 */
    setDraft({}) /* Draft을 새 상태로 갱신한다 */
    setNewFile(undefined) /* 신규 파일을 새 상태로 갱신한다 */
    setSaveError('') /* SaveError을 새 상태로 갱신한다 */
    setSaved('') /* 저장된을 새 상태로 갱신한다 */
    setReload((previous) => previous + 1) /* Reload를 새 상태로 갱신한다 */
  } /* loadSource의 처리 범위를 닫는다 */

  function switchConfiguration(id: string) { /* ID를 받아 Terraform 소스의 switchConfiguration 작업을 처리한다 */
    setPendingConfiguration(undefined) /* 대기 중인 구성을 새 상태로 갱신한다 */
    setConfigurationId(id) /* 구성 ID를 새 상태로 갱신한다 */
    loadSource() /* Terraform 소스에서 loadSource를 호출한다 */
  } /* switchConfiguration의 처리 범위를 닫는다 */

  const selected = source?.files.find((file) => file.path === path) /* 선택한 조건을 만족하는 항목을 찾는다 */
  const canRead = source?.status === 'ready' || source?.status === 'empty' /* canRead 값을 결정할 조건을 비교한다 */
  const writable = canRead && source.writable === true /* writable 값을 결정할 조건을 비교한다 */
  const directories = source?.directories ?? []
  const newPath = newFile?.path && (newFile.parent ? newFile.parent + '/' + newFile.path : newFile.path)
  const newPathError = newFile && newPath && newEntryError(newPath, newFile.kind, directories, source?.files ?? [])
  const change = newFile && writable && newPath && !newPathError
    ? { path: newPath, content: newFile.content, create: true, ...(newFile.kind === 'directory' && { kind: newFile.kind }) }
    : !newFile && writable && selected?.editable && Object.hasOwn(draft, selected.path)
      ? { path: selected.path, content: draft[selected.path], create: false }
      : undefined

  function beginAdd(kind: TerraformFileDraft['kind']) {
    const parent = path && directories.includes(path) ? path : parentPath(path ?? '')
    changeNewFile({ kind, parent: directories.includes(parent) ? parent : '', path: '', content: '' })
  }

  async function createRoot(name: string): Promise<string> {
    if (!catalog || !creatingRoot || !active || !open || !pending || hasDraft || pendingConfiguration || saveRequest.current) return ''
    const controller = new AbortController()
    saveRequest.current = controller
    setSaving(true)
    try {
      const created = await postTerraform<TerraformConfigurations['configurations'][number]>(
        root + '/source', { configuration_id: name }, controller.signal)
      if (controller.signal.aborted) return ''
      if (created?.id !== name || created.label !== name) return '폴더 생성 결과를 확인하지 못했습니다. 목록을 다시 여세요.'
      // 편집기에서만 선택한다. 스택은 첫 Plan을 승인할 때 연결한다.
      const configurations = [...catalog.configurations, created].sort((a, b) => a.id.localeCompare(b.id))
      setCatalog({ ...catalog, configurations })
      setCreatingRoot(false)
      switchConfiguration(name)
      return ''
    } catch (error) {
      return controller.signal.aborted ? '' : requestMessage(error, '폴더를 만들지 못했습니다. 다시 시도하세요.')
    } finally {
      if (saveRequest.current === controller) {
        saveRequest.current = null
        setSaving(false)
      }
    }
  }

  async function save() { /* Terraform 소스에서 save 작업을 처리한다 */
    if (!change || source?.configuration_id !== configurationId || !active || !open || pendingConfiguration || saveRequest.current) return /* 변경 값이 비교 기준과 일치하는지 확인한다 */
    const controller = new AbortController() /* Terraform 소스 요청을 취소할 제어 객체를 만든다 */
    saveRequest.current = controller /* Terraform 소스의 saveRequest.current을 정한다 */
    setSaving(true) /* Saving을 새 상태로 갱신한다 */
    setSaveError('') /* SaveError을 새 상태로 갱신한다 */
    setSaved('') /* 저장된을 새 상태로 갱신한다 */
    try { /* Terraform 소스 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const result = await putTerraform<TerraformSource>(root + '/source', { configuration_id: configurationId, ...change }, controller.signal) /* 비동기 작업을 마친 뒤 결과를 받는다 */
      if (controller.signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
      if (result.configuration_id !== configurationId || result.status !== 'ready' || !Array.isArray(result.files) /* result.configuration_id 값이 비교 기준과 일치하는지 확인한다 */
        || (newFile?.kind === 'directory'
          ? !result.directories?.includes(change.path)
          : !result.files.some(file => file.path === change.path))) { /* 앞 조건이 거짓이면 이 조건도 검사한다 */
        setSaveError('저장 응답을 확인하지 못했습니다. 같은 구성의 원본을 확인하세요.') /* SaveError을 새 상태로 갱신한다 */
        return /* Terraform 소스 처리를 여기서 끝낸다 */
      } /* save의 처리 범위를 닫는다 */
      setSource(result) /* 원본을 새 상태로 갱신한다 */
      setPath(change.path) /* 경로를 새 상태로 갱신한다 */
      setNewFile(undefined) /* 신규 파일을 새 상태로 갱신한다 */
      setDraft((previous) => { /* Draft을 새 상태로 갱신한다 */
        const next = { ...previous } /* Terraform 소스의 다음을 정한다 */
        delete next[change.path] /* delete를 save 처리에 사용한다 */
        return next /* 다음을 호출부에 반환한다 */
      }) /* save의 처리 범위를 닫는다 */
      setSaved(change.path) /* 저장된을 새 상태로 갱신한다 */
    } catch (error) { /* Terraform 소스에서 처리 중 발생한 오류를 받아 처리한다 */
      if (!controller.signal.aborted) setSaveError(requestMessage(error, '파일을 저장하지 못했습니다. 다시 시도하세요.')) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    } finally { /* Terraform 소스 성공 여부와 관계없이 마무리한다 */
      if (saveRequest.current === controller) { /* saveRequest.current 값이 비교 기준과 일치하는지 확인한다 */
        saveRequest.current = null /* saveRequest.current 값이 아직 없음을 나타낸다 */
        setSaving(false) /* Saving을 새 상태로 갱신한다 */
      } /* save의 처리 범위를 닫는다 */
    } /* save의 처리 범위를 닫는다 */
  } /* save의 처리 범위를 닫는다 */

  function edit(original: TerraformSourceFile, value: string) { /* original, 값을 받아 Terraform 소스의 edit 작업을 처리한다 */
    if (!writable || !original.editable || saving) return /* writable 조건이 성립하지 않는 경우를 처리한다 */
    setSaveError('') /* SaveError을 새 상태로 갱신한다 */
    setSaved('') /* 저장된을 새 상태로 갱신한다 */
    setDraft((previous) => { /* Draft을 새 상태로 갱신한다 */
      const next = { ...previous } /* Terraform 소스의 다음을 정한다 */
      if (value === original.content.replaceAll('\r\n', '\n')) delete next[original.path] /* 값 값이 비교 기준과 일치하는지 확인한다 */
      else next[original.path] = value /* 앞의 조건이 맞지 않을 때 적용할 값을 선택한다 */
      return next /* 다음을 호출부에 반환한다 */
    }) /* edit의 처리 범위를 닫는다 */
  } /* edit의 처리 범위를 닫는다 */

  function changeNewFile(file?: TerraformFileDraft) { /* 파일을 받아 Terraform 소스의 changeNewFile 작업을 처리한다 */
    setSaveError('') /* SaveError을 새 상태로 갱신한다 */
    setSaved('') /* 저장된을 새 상태로 갱신한다 */
    setNewFile(file) /* 신규 파일을 새 상태로 갱신한다 */
  } /* changeNewFile의 처리 범위를 닫는다 */

  const loading = !catalog && !catalogError ? 'Terraform 구성 불러오는 중' /* 로딩 여부 값을 결정할 조건을 비교한다 */
    : configurationId && !source && !sourceError ? '원본 파일 불러오는 중' : '' /* Terraform 소스 조건이 거짓일 때 사용할 값을 정한다 */
  const indicator = saving ? '저장 중' : loading /* 조건에 맞춰 indicator을 선택한다 */

  return <>{/* Terraform 소스에 표시할 요소를 반환한다 */}
    <button ref={trigger} type="button" className="btn btn-outline ops-button" aria-haspopup="dialog" onClick={() => { /* Terraform 소스 작업 버튼을 화면에 배치한다 */
      setCreatingRoot(false)
      setCatalog(undefined) /* 카탈로그를 새 상태로 갱신한다 */
      setCatalogError('') /* 카탈로그 오류를 새 상태로 갱신한다 */
      setConfigurationId('') /* 구성 ID를 새 상태로 갱신한다 */
      setPendingConfiguration(undefined) /* 대기 중인 구성을 새 상태로 갱신한다 */
      loadSource() /* Terraform 소스에서 loadSource를 호출한다 */
      setOpen(true) /* 열림 여부를 새 상태로 갱신한다 */
      dialog.current?.showModal() /* 대화상자를 TerraformSourceControl 처리에 사용한다 */
    }}>Terraform 파일</button>{/* TerraformSourceControl의 처리 단계를 마친다 */}
    <Dialog ref={dialog} className="console-source-dialog" aria-labelledby={titleId} /* Terraform 소스에서 Dialog을 렌더링한다 */
      dismissBlocked={saving} /* dismissBlocked를 하위 컴포넌트에 전달한다 */
      onClose={() => { /* onClose를 하위 컴포넌트에 전달한다 */
        setOpen(false) /* 열림 여부를 새 상태로 갱신한다 */
        if (active) trigger.current?.focus({ preventScroll: true }) /* 활성 조건에 따라 Terraform 소스 처리를 나눈다 */
      }}>{/* TerraformSourceControl의 처리 범위를 닫는다 */}
      <header className="console-source-header">{/* Terraform 소스 머리글을 배치한다 */}
        <div><h2 id={titleId}>Terraform 파일</h2><p className="subtle">{stack.display_name} · {stack.project} · {stack.region}</p></div>{/* Terraform 소스 영역을 배치한다 */}
        <button type="button" className="console-close" aria-label="Terraform 파일 닫기" autoFocus disabled={saving} /* Terraform 소스 작업 버튼을 화면에 배치한다 */
          onClick={() => dialog.current?.close()}><X size={19} aria-hidden="true" /></button>{/* Terraform 소스에서 클릭할 때 처리할 작업을 연결한다 */}
      </header>{/* Terraform 소스 머리글을 닫는다 */}
      <div className="console-source-body" aria-busy={saving}>{/* Terraform 소스 영역을 배치한다 */}
        {catalog && creatingRoot ? <TerraformRootForm choices={catalog.configurations} saving={saving}
          onCancel={() => setCreatingRoot(false)} onCreate={createRoot} /> : <>
          {catalog && <div className="console-root-row">
            <TerraformConfigurationSelect configurations={catalog.configurations} value={pendingConfiguration ?? configurationId}
              requireSelection={pending} disabled={saving || !catalog.configurations.length} onChange={(id) => {
                if (id === configurationId) setPendingConfiguration(undefined)
                else if (hasDraft) setPendingConfiguration(id)
                else switchConfiguration(id)
              }} />
            {pending && <button type="button" className="btn btn-outline ops-button" disabled={saving || hasDraft}
              title={hasDraft ? '먼저 편집 내용을 저장하거나 취소하세요.' : '최상위 Terraform 폴더 만들기'}
              onClick={() => setCreatingRoot(true)}><FolderPlus size={16} aria-hidden="true" /> 새 폴더</button>}
          </div>}
          {pendingConfiguration && <div className="console-source-switch">{/* 표시 조건에 맞는 Terraform 소스 내용만 렌더링한다 */}
            <p role="status">구성을 바꾸면 저장하지 않은 편집 내용이 지워집니다.</p>{/* ‘구성을 바꾸면 저장하지 않은 편집 내용이 지워집니다.’ 문단을 표시한다 */}
            <div className="inventory-actions">{/* Terraform 소스 영역을 배치한다 */}
              <button type="button" className="btn btn-outline ops-button" onClick={() => setPendingConfiguration(undefined)}>취소</button>{/* ‘취소’ 버튼을 표시한다 */}
              <button type="button" className="btn btn-solid ops-button" onClick={() => switchConfiguration(pendingConfiguration)}>구성 바꾸기</button>{/* ‘구성 바꾸기’ 버튼을 표시한다 */}
            </div>{/* Terraform 소스 영역을 닫는다 */}
          </div>}{/* Terraform 소스 영역을 닫는다 */}
          {catalogError && <p role="alert">{catalogError}</p>}{/* 표시 조건에 맞는 Terraform 소스 내용만 렌더링한다 */}
          {(sourceError || source?.error) && <p role="alert">{sourceError || source?.error}</p>}{/* 표시 조건에 맞는 Terraform 소스 내용만 렌더링한다 */}
          {source?.status === 'unavailable' && !source.error && <p>Terraform 원본을 불러올 수 없습니다.</p>}{/* 표시 조건에 맞는 Terraform 소스 내용만 렌더링한다 */}
          {!pendingConfiguration && canRead && <>{/* 표시 조건에 맞는 Terraform 소스 내용만 렌더링한다 */}
            {!writable && <p className="subtle">이 구성은 읽기 전용입니다.</p>}{/* 표시 조건에 맞는 Terraform 소스 내용만 렌더링한다 */}
            <TerraformSourceWorkspace files={source.files} directories={directories} selectedPath={path} selected={selected} draft={draft} /* Terraform 소스에서 TerraformSourceWorkspace를 렌더링한다 */
              onSelect={(filePath) => { setPath(filePath); setSaveError(''); setSaved('') }} onEdit={edit} /* onSelect을 하위 컴포넌트에 전달한다 */
              newFile={newFile} onNewFileChange={changeNewFile} saving={saving} writable={writable} />{/* 신규 파일을 하위 컴포넌트에 전달한다 */}
          </>}{/* Terraform 소스에서 여러 요소를 추가 태그 없이 묶는다 */}
          {!pendingConfiguration && newPathError && <p role="status">{newPathError}</p>}{/* 표시 조건에 맞는 Terraform 소스 내용만 렌더링한다 */}
          {!pendingConfiguration && saveError && <p role="alert">{saveError}</p>}{/* 표시 조건에 맞는 Terraform 소스 내용만 렌더링한다 */}
          {!pendingConfiguration && (catalogError || indicator || configurationId) && <div className="console-source-toolbar">{/* 표시 조건에 맞는 Terraform 소스 내용만 렌더링한다 */}
            <span role="status">{indicator /* Terraform 소스 문구를 배치한다 */
              ? <><ResourceMark status={{ label: indicator, tone: 'blue' }} /><span className="visually-hidden">{indicator}</span></> /* Terraform 소스 조건이 참일 때 사용할 값을 정한다 */
              : saved && <><code>{saved}</code> 저장 완료</>}</span>{/* Terraform 소스 조건이 거짓일 때 사용할 값을 정한다 */}
            <div className="inventory-actions">{/* Terraform 소스 영역을 배치한다 */}
              {catalogError && <button type="button" className="btn btn-outline ops-button" onClick={() => { /* 표시 조건에 맞는 Terraform 소스 내용만 렌더링한다 */
                setCatalogError('') /* 카탈로그 오류를 새 상태로 갱신한다 */
                setCatalogRetry((previous) => previous + 1) /* CatalogRetry를 새 상태로 갱신한다 */
              }}>구성 다시 불러오기</button>}{/* TerraformSourceControl의 처리 단계를 마친다 */}
              {(source || sourceError) && !newFile && <button type="button" className="btn btn-outline ops-button" /* 표시 조건에 맞는 Terraform 소스 내용만 렌더링한다 */
                disabled={saving} onClick={loadSource}>{hasDraft ? '초안 버리고 원본 다시 불러오기' : '원본 다시 불러오기'}</button>}{/* Terraform 소스에서 조작을 막을 조건을 지정한다 */}
              {writable && source.directories && !newFile && <button type="button" className="btn btn-outline ops-button" disabled={saving}
                onClick={() => beginAdd('directory')}><FolderPlus size={16} aria-hidden="true" /> 하위 폴더 추가</button>}
              {writable && !newFile && <button type="button" className="btn btn-outline ops-button" disabled={saving} /* 표시 조건에 맞는 Terraform 소스 내용만 렌더링한다 */
                onClick={() => beginAdd('file')}><FilePlus2 size={16} aria-hidden="true" /> 파일 추가</button>}{/* Terraform 소스에서 클릭할 때 처리할 작업을 연결한다 */}
              {newFile && <button type="button" className="btn btn-outline ops-button" disabled={saving} /* 표시 조건에 맞는 Terraform 소스 내용만 렌더링한다 */
                onClick={() => changeNewFile(undefined)}>추가 취소</button>}{/* Terraform 소스에서 클릭할 때 처리할 작업을 연결한다 */}
              {writable && (newFile || selected?.editable) && <button type="button" className="btn btn-solid ops-button" /* 표시 조건에 맞는 Terraform 소스 내용만 렌더링한다 */
                disabled={!change || saving} onClick={() => void save()}><Save size={16} aria-hidden="true" /> 저장</button>}{/* Terraform 소스에서 조작을 막을 조건을 지정한다 */}
            </div>{/* Terraform 소스 영역을 닫는다 */}
          </div>}{/* Terraform 소스 영역을 닫는다 */}
        </>}
      </div>{/* Terraform 소스 영역을 닫는다 */}
    </Dialog>{/* Terraform 소스 Dialog을 닫는다 */}
  </> /* Terraform 소스에서 여러 요소를 추가 태그 없이 묶는다 */
} /* TerraformSourceControl의 처리 범위를 닫는다 */
