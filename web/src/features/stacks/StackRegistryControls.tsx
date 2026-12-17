import { Dialog } from '../../components/Dialog'
import { Plus, X } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import type { AwsInventory } from '../../observations/awsInventory'
import type { ManagedStack } from './stackScope'
import { StackSelector } from './StackSelector'
import { discoverVpcs, readVpcRegions, readVpcTemplates, registerStack, setStackHidden, updateStack } from './stackRegistryApi'
import type { DiscoveredVpc, VpcMode, VpcTemplate } from './stackRegistryApi'

type Task = { kind: 'register' } | { kind: 'settings'; stack: ManagedStack } | { kind: 'hidden'; stacks: ManagedStack[] }
type Lookup<T> = { values?: T[]; error?: string }

export function StackRegistryControls({ stacks, hiddenStacks, canHide, active, inventory, empty, refresh, onSelect, onSaved }: {
  stacks: ManagedStack[]; hiddenStacks: ManagedStack[]; canHide: boolean
  active?: string; inventory?: AwsInventory; empty: boolean
  refresh?: ReactNode
  onSelect: (id: string) => void; onSaved: (preferredStackId?: string) => void
}) {
  const [task, setTask] = useState<Task>()
  const trigger = useRef<HTMLButtonElement | null>(null)
  const addButton = useRef<HTMLButtonElement>(null)
  function open(button: HTMLButtonElement, next: Task) {
    trigger.current = button
    setTask(next)
  }

  return <>
    <div className="console-stack-tools">
      {empty && (hiddenStacks.length ? <p><strong>표시 중인 스택이 없습니다.</strong></p>
        : <p><strong>등록된 스택이 없습니다.</strong> VPC를 연결하거나 Terraform 폴더를 선택하세요.</p>)}
      <div className="console-stack-actions" role="group" aria-label="스택 도구">
        {canHide && hiddenStacks.length > 0 && <button className="btn btn-outline ops-button" type="button"
          aria-haspopup="dialog" onClick={(event) => open(event.currentTarget, { kind: 'hidden', stacks: hiddenStacks })}>
          숨긴 스택 ({hiddenStacks.length})
        </button>}
        <button ref={addButton} className="btn btn-solid ops-button" type="button"
          aria-haspopup="dialog" onClick={(event) => open(event.currentTarget, { kind: 'register' })}>
          <Plus size={16} aria-hidden="true" />스택 추가
        </button>
        {refresh}
      </div>
    </div>
    <StackSelector stacks={stacks} active={active} inventory={inventory} onSelect={onSelect}
      onSettings={(stack, button) => open(button, { kind: 'settings', stack })} />
    {task && <StackRegistryDialog task={task} canHide={canHide} onSaved={(id, visibilityChanged) => {
      if (visibilityChanged) trigger.current = addButton.current
      onSaved(id)
    }} onClose={() => {
      setTask(undefined)
      window.requestAnimationFrame(() => {
        const target = trigger.current?.isConnected ? trigger.current : addButton.current
        target?.focus({ preventScroll: true })
      })
    }} />}
  </>
}

function StackRegistryDialog({ task, canHide, onClose, onSaved }: {
  task: Task; canHide: boolean; onClose: () => void; onSaved: (id?: string, visibilityChanged?: boolean) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const request = useRef<AbortController | null>(null)
  const id = useId()
  const [displayName, setDisplayName] = useState(task.kind === 'settings' ? task.stack.display_name : '')
  const [mode, setMode] = useState<VpcMode>(task.kind === 'settings' ? 'existing' : 'new')
  const [region, setRegion] = useState('')
  const [template, setTemplate] = useState('')
  const [vpcId, setVpcId] = useState('')
  const [regions, setRegions] = useState<Lookup<string>>({})
  const [templates, setTemplates] = useState<Lookup<VpcTemplate>>({})
  const [discoveryResult, setDiscovery] = useState<Lookup<DiscoveredVpc> & { region?: string }>({})
  const [catalogRetry, setCatalogRetry] = useState(0)
  const [discoveryRetry, setDiscoveryRetry] = useState(0)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const registering = task.kind === 'register'
  const stack = task.kind === 'settings' ? task.stack : undefined
  const canAttach = stack?.vpc_mode === 'existing' && stack.terraform_available === false && !stack.configuration_id
  const showTemplate = registering || canAttach
  const terraformOnly = mode === 'terraform'
  const discovering = registering && mode === 'existing'
  const discovery = discoveryResult.region === region ? discoveryResult : {}

  useEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal()
    return () => request.current?.abort()
  }, [])

  useEffect(() => {
    if (!showTemplate) return
    const controller = new AbortController()
    const { signal } = controller
    if (registering) {
      setRegions({})
      void readVpcRegions(signal, terraformOnly).then((values) => {
        if (signal.aborted) return
        setRegions({ values })
        setRegion((current) => values.includes(current) ? current : values[0] ?? '')
      }).catch((error: Error) => { if (!signal.aborted) setRegions({ error: error.message }) })
    }
    return () => controller.abort()
  }, [catalogRetry, registering, showTemplate, terraformOnly])

  useEffect(() => {
    if (!showTemplate) return
    const controller = new AbortController()
    const { signal } = controller
    void readVpcTemplates(signal).then((values) => {
      if (!signal.aborted) setTemplates({ values })
    }).catch((error: Error) => { if (!signal.aborted) setTemplates({ error: error.message }) })
    return () => controller.abort()
  }, [catalogRetry, showTemplate])

  useEffect(() => {
    if (!discovering || !region) return
    const controller = new AbortController()
    const { signal } = controller
    void discoverVpcs(region, signal).then((values) => {
      if (!signal.aborted) setDiscovery({ region, values })
    }).catch((error: Error) => { if (!signal.aborted) setDiscovery({ region, error: error.message }) })
    return () => controller.abort()
  }, [discovering, discoveryRetry, region])

  function resetDiscovery() {
    setVpcId('')
    setDiscovery({})
    setError('')
  }

  const compatible = templates.values?.filter(({ vpc_modes }) => vpc_modes.includes(mode)) ?? []
  const chosenTemplate = compatible.find(({ id: templateId }) => templateId === template)
  const chosenVpc = discovery.values?.find((vpc) => vpc.vpc_id === vpcId && !vpc.already_registered)
  const name = displayName.trim()
  const validName = Boolean(name && [...name].length <= 80)
  const nameChanged = stack && name !== stack.display_name
  const templateValid = !template || Boolean(chosenTemplate)
  const canSave = validName && templateValid && (stack ? Boolean(nameChanged || chosenTemplate)
    : Boolean(regions.values?.includes(region) && (discovering ? chosenVpc : chosenTemplate)))

  function close() {
    dialog.current?.close()
    onClose()
  }

  async function save(
    action: (signal: AbortSignal) => Promise<string | undefined>, fallback: string, visibilityChanged = false,
  ) {
    if (request.current) return
    const controller = new AbortController()
    request.current = controller
    setSaving(true)
    setError('')
    try {
      const preferred = await action(controller.signal)
      if (controller.signal.aborted) return
      onSaved(preferred, visibilityChanged)
      close()
    } catch (error) {
      if (!controller.signal.aborted) setError(error instanceof Error ? error.message : fallback)
    } finally {
      if (request.current === controller) {
        request.current = null
        if (!controller.signal.aborted) setSaving(false)
      }
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!canSave || task.kind === 'hidden') return
    void save(async (signal) => {
      const saved = task.kind === 'register' ? await registerStack({
        display_name: name, region, vpc_mode: mode,
        configuration_id: chosenTemplate?.id, vpc_id: discovering ? chosenVpc?.vpc_id : undefined,
      }, signal) : await updateStack(task.stack.stack_id, {
        display_name: nameChanged ? name : undefined,
        configuration_id: chosenTemplate?.id,
      }, signal)
      if (!saved?.stack_id || (task.kind === 'settings' && saved.stack_id !== task.stack.stack_id)) {
        throw new Error('저장한 스택을 확인하지 못했습니다. AWS 환경 목록을 다시 확인하세요.')
      }
      return registering ? saved.stack_id : undefined
    }, '스택 설정을 저장하지 못했습니다.')
  }

  function changeVisibility(stackId: string, hidden: boolean) {
    void save(async (signal) => {
      await setStackHidden(stackId, hidden, signal)
      return undefined
    }, hidden ? '스택을 숨기지 못했습니다.' : '스택을 다시 표시하지 못했습니다.', true)
  }

  const title = task.kind === 'hidden' ? '숨긴 스택' : registering ? '스택 추가' : '스택 설정'
  const catalogError = regions.error || templates.error

  return <Dialog className="console-source-dialog console-stack-dialog" ref={dialog} aria-labelledby={id + '-title'}
    dismissBlocked={saving} onCancel={(event) => { event.preventDefault(); close() }}>
    <header className="console-source-header">
      <div><h2 id={id + '-title'}>{title}</h2>
        {stack && <p className="subtle"><code>{stack.region}</code>{stack.vpc_id && <> · <code>{stack.vpc_id}</code></>}</p>}</div>
      <button type="button" className="console-close" aria-label="닫기" disabled={saving} onClick={close}>
        <X size={19} aria-hidden="true" />
      </button>
    </header>
    {task.kind === 'hidden' ? <div className="console-source-body">
      <ul className="console-hidden-vpcs">
        {task.stacks.map((item) => <li key={item.stack_id}>
          <span><strong>{item.display_name}</strong>
            <small className="mono">{item.region}{item.vpc_id && ' · ' + item.vpc_id}</small>
          </span>
          <button type="button" className="btn btn-outline ops-button" disabled={saving}
            aria-label={item.display_name + ' 목록에 다시 표시'} onClick={() => changeVisibility(item.stack_id, false)}>다시 표시</button>
        </li>)}
      </ul>
      {error && <p className="console-destroy-state is-error" role="alert">{error}</p>}
    </div> : <form className="console-source-body" onSubmit={submit}>
      <fieldset className="console-stack-fields" disabled={saving}>
        {registering && <fieldset className="console-vpc-choices">
          <legend>연결 방식</legend>
          <div className="console-vpc-modes">{(['new', 'existing', 'terraform'] as const).map((value) => <label key={value} className="console-vpc-option">
            <input type="radio" name={id + '-mode'} checked={mode === value} onChange={() => {
              setMode(value); setTemplate(''); resetDiscovery()
            }} />
            <strong>{value === 'terraform' ? '일반 Terraform' : value === 'new' ? '새 VPC' : '기존 VPC'}</strong>
          </label>)}</div>
        </fieldset>}
        <div className="console-stack-fields-identity">
          <label className="console-stack-field">표시 이름
            <input value={displayName} placeholder={registering ? '예: 개발 환경' : undefined} autoFocus={!registering}
              required onChange={(event) => { setDisplayName(event.currentTarget.value); setError('') }} />
          </label>
          {registering && <label className="console-stack-field">AWS 리전
            <select value={region} disabled={!regions.values?.length} onChange={(event) => {
              setRegion(event.currentTarget.value); resetDiscovery()
            }}>
              {!regions.values?.length && <option value="">{regions.error ? '리전 조회 실패' : regions.values ? '선택 가능한 리전 없음' : '리전 불러오는 중'}</option>}
              {regions.values?.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </label>}
        </div>
        {name && !validName && <p className="subtle" role="status">표시 이름은 80자까지 입력하세요.</p>}
        {discovering && region && <fieldset className="console-vpc-choices">
          <legend>연결할 VPC</legend>
          {discovery.error ? <p role="alert">{discovery.error}</p>
            : !discovery.values ? <p role="status">이 리전의 VPC를 불러오는 중입니다.</p>
              : !discovery.values.length ? <p className="subtle">이 리전에 조회된 VPC가 없습니다.</p>
                : <div className="console-vpc-results">{discovery.values.map((vpc) => <label key={vpc.vpc_id}
                  className="console-vpc-option">
                  <input type="radio" name={id + '-vpc'} value={vpc.vpc_id} checked={vpcId === vpc.vpc_id}
                    disabled={vpc.already_registered} onChange={() => { setVpcId(vpc.vpc_id); setError('') }} />
                  <span><strong>{vpc.name || vpc.vpc_id}</strong>
                    {(vpc.name || vpc.cidr_block) && <small className="mono">
                      {[vpc.name && vpc.vpc_id, vpc.cidr_block].filter(Boolean).join(' · ')}
                    </small>}</span>
                  {vpc.already_registered && <small>연결됨</small>}
                </label>)}</div>}
          {(discovery.values || discovery.error) && <button className="btn btn-text ops-button" type="button" onClick={() => {
            resetDiscovery(); setDiscoveryRetry((previous) => previous + 1)
          }}>VPC 다시 조회</button>}
        </fieldset>}
        {showTemplate && <>
          <label className="console-stack-field">{canAttach ? 'Terraform 구성 연결' : 'Terraform 구성'}
            <select value={template} disabled={!compatible.length} onChange={(event) => {
              setTemplate(event.currentTarget.value); setError('')
            }}>
              <option value="">{discovering ? '관측 전용' : canAttach && compatible.length ? '관측 전용 유지'
                : compatible.length ? '구성 선택' : templates.error ? '구성 조회 실패'
                  : templates.values ? '호환 구성 없음' : '구성 불러오는 중'}</option>
              {compatible.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label>
          {(discovering || canAttach) && !template
            ? <p className="subtle">관측 전용에서는 기존 AWS 리소스를 조회합니다.</p>
            : mode === 'terraform' ? <p className="subtle">{compatible.length || !templates.values
              ? '선택한 폴더를 이 스택에 연결합니다. 인프라 구성을 누르면 적용할 변경 사항을 먼저 보여줍니다.'
              : '관리 VM의 terraform/ 아래에 폴더를 만들고 .tf 또는 .tf.json 파일을 넣은 뒤 이 창을 다시 여세요.'}</p>
            : <p className="subtle">구성 등록 후 인프라 구성에서 운영 Plan을 검토하고 승인합니다.</p>}
        </>}
      </fieldset>
      {catalogError && <div>
        <p role="alert">{[regions.error, templates.error].filter(Boolean).join(' ')}</p>
        <button className="btn btn-text ops-button" type="button" disabled={saving} onClick={() => {
          setRegions((previous) => previous.error ? {} : previous)
          setTemplates((previous) => previous.error ? {} : previous)
          setCatalogRetry((previous) => previous + 1)
        }}>목록 다시 불러오기</button>
      </div>}
      {error && <p className="console-destroy-state is-error" role="alert">{error}</p>}
      <footer className="inventory-actions console-stack-dialog-actions">
        {stack && canHide && <button className="btn btn-outline ops-button console-stack-hide" type="button"
          disabled={saving} onClick={() => changeVisibility(stack.stack_id, true)}>목록에서 숨기기</button>}
        <button className="btn btn-outline ops-button" type="button" disabled={saving} onClick={close}>취소</button>
        <button className="btn btn-solid ops-button" type="submit" disabled={!canSave || saving} aria-busy={saving}>
          {saving ? '저장 중' : registering ? mode === 'terraform' ? '스택 생성' : discovering ? 'VPC 연결' : 'VPC 등록' : '저장'}
        </button>
      </footer>
    </form>}
  </Dialog>
}
