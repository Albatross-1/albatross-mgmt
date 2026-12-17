import './vpcConnection.css'
import { LoadingRows } from '../../components/PanelLoading'
import { StackRemovalDialog } from './StackRemovalDialog'
import { Dialog } from '../../components/Dialog' /* 스택 설정에 필요한 Dialog 모듈을 불러온다 */
import { Plus, RefreshCw, Trash2, X } from 'lucide-react' /* 스택 설정에 쓸 아이콘을 선택한다 */
import { useEffect, useId, useRef, useState } from 'react' /* 스택 설정에 필요한 React 기능을 불러온다 */
import type { FormEvent, ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import type { AwsInventory } from '../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import type { ManagedStack } from './stackScope' /* stackScope에서 타입 정보만 가져온다 */
import { StackSelector } from './StackSelector' /* 스택 설정에 필요한 StackSelector 모듈을 불러온다 */
import { discoverVpcs, readVpcRegions, readVpcTemplates, registerStack, setStackHidden, updateStack } from './stackRegistryApi' /* 스택 설정에 필요한 stackRegistryApi 모듈을 불러온다 */
import type { DiscoveredVpc, VpcTemplate } from './stackRegistryApi' /* stackRegistryApi에서 타입 정보만 가져온다 */

type Task = { kind: 'register' } | { kind: 'connect' } | { kind: 'settings'; stack: ManagedStack } | { kind: 'hidden'; stacks: ManagedStack[] } /* 스택 설정에서 사용할 Task 타입을 정의한다 */
type Lookup<T> = { values?: T[]; error?: string } /* 스택 설정에서 사용할 Lookup 타입을 정의한다 */

export function StackRegistryControls({ stacks, hiddenStacks, canHide, active, inventory, empty, refresh, onSelect, onSaved }: { /* 스택 설정의 StackRegistryControls을 화면에 구성한다 */
  stacks: ManagedStack[]; hiddenStacks: ManagedStack[]; canHide: boolean /* 스택 목록 항목에 대응하는 값을 지정한다 */
  active?: string; inventory?: AwsInventory; empty: boolean /* 활성 항목에 대응하는 값을 지정한다 */
  refresh?: ReactNode /* refresh 항목에 대응하는 값을 지정한다 */
  onSelect: (id: string) => void; onSaved: (preferredStackId?: string) => void /* onSelect 호출에 필요한 인수를 정한다 */
}) { /* StackRegistryControls의 처리 단계를 마친다 */
  const [removalId, setRemovalId] = useState<string>()
  const selected = stacks.find(stack => stack.stack_id === active)
  useEffect(() => { setRemovalId(undefined) }, [active])
  const [task, setTask] = useState<Task>() /* 작업을 화면 상태로 두고 갱신 함수를 받는다 */
  const trigger = useRef<HTMLButtonElement | null>(null) /* 렌더링 사이에 계기를 보관할 참조를 만든다 */
  const addButton = useRef<HTMLButtonElement>(null) /* 렌더링 사이에 addButton을 보관할 참조를 만든다 */
  function open(button: HTMLButtonElement, next: Task) { /* 버튼, 다음을 받아 스택 설정의 open 작업을 처리한다 */
    trigger.current = button /* 스택 설정의 trigger.current을 정한다 */
    setTask(next) /* 작업을 새 상태로 갱신한다 */
  } /* open의 처리 범위를 닫는다 */

  return <>{/* 스택 설정에 표시할 요소를 반환한다 */}
    <div className="console-stack-tools">{/* 스택 설정 영역을 배치한다 */}
      {empty && (hiddenStacks.length ? <p><strong>표시 중인 스택이 없습니다.</strong></p> /* 표시 조건에 맞는 스택 설정 내용만 렌더링한다 */
        : <p><strong>등록된 스택이 없습니다.</strong> 스택을 추가하거나 기존 VPC를 연결하세요.</p>)}{/* 스택 설정 조건이 거짓일 때 사용할 값을 정한다 */}
      <div className="console-stack-actions" role="group" aria-label="스택 도구">{/* 스택 설정 영역을 배치한다 */}
        {canHide && hiddenStacks.length > 0 && <button className="btn btn-outline ops-button" type="button" /* 표시 조건에 맞는 스택 설정 내용만 렌더링한다 */
          aria-haspopup="dialog" onClick={(event) => open(event.currentTarget, { kind: 'hidden', stacks: hiddenStacks })}>{/* 스택 설정에서 접근성 상태를 보조 기기에 전달한다 */}
          숨긴 스택 ({hiddenStacks.length})
        </button>}{/* 1행 스택 설정에 원문을 유지해 문자열을 연결한다 · 스택 설정 버튼을 닫는다 */}
        <button className="btn btn-outline ops-button" type="button" /* 기존 VPC 연결은 새 스택 등록과 구분한다 */
          aria-haspopup="dialog" onClick={(event) => open(event.currentTarget, { kind: 'connect' })}>{/* 연결할 VPC를 조회한다 */}
          기존 VPC 연결{/* 기존 AWS 리소스를 조회하는 경로를 유지한다 */}
        </button>{/* 기존 VPC 전용 진입점 */}
        {selected && <button className="btn btn-outline ops-button stack-removal-open" type="button"
          aria-haspopup="dialog" onClick={() => setRemovalId(selected.stack_id)}>
          <Trash2 size={16} aria-hidden="true" />스택 삭제
        </button>}
        <button ref={addButton} className="btn btn-solid ops-button" type="button" /* 스택 설정 작업 버튼을 화면에 배치한다 */
          aria-haspopup="dialog" onClick={(event) => open(event.currentTarget, { kind: 'register' })}>{/* 스택 설정에서 접근성 상태를 보조 기기에 전달한다 */}
          <Plus size={16} aria-hidden="true" />스택 추가
        </button>{/* 1행 스택 설정의 장식 요소를 화면 읽기 순서에서 뺀다 · 스택 설정 버튼을 닫는다 */}
        {refresh}{/* refresh을 화면에 표시한다 */}
      </div>{/* 스택 설정 영역을 닫는다 */}
    </div>{/* 스택 설정 영역을 닫는다 */}
    <StackSelector stacks={stacks} active={active} inventory={inventory} onSelect={onSelect} /* 스택 설정에서 StackSelector을 렌더링한다 */
      onSettings={(stack, button) => open(button, { kind: 'settings', stack })} />{/* onSettings을 하위 컴포넌트에 전달한다 */}
    {selected && removalId === selected.stack_id && <StackRemovalDialog key={removalId} stack={selected}
      onClose={() => setRemovalId(undefined)} onDeleted={() => {
        setRemovalId(undefined)
        onSaved()
        window.requestAnimationFrame(() => addButton.current?.focus({ preventScroll: true }))
      }} />}
    {task && <StackRegistryDialog task={task} canHide={canHide} onSaved={(id, visibilityChanged) => { /* 표시 조건에 맞는 스택 설정 내용만 렌더링한다 */
      if (visibilityChanged) trigger.current = addButton.current /* visibilityChanged 조건에 따라 스택 설정 처리를 나눈다 */
      onSaved(id) /* 스택 설정에서 onSaved를 호출한다 */
    }} onClose={() => { /* 스택 설정에서 사용할 콜백의 입력과 동작을 지정한다 */
      setTask(undefined) /* 작업을 새 상태로 갱신한다 */
      window.requestAnimationFrame(() => { /* 스택 설정에서 requestAnimationFrame를 호출한다 */
        const target = trigger.current?.isConnected ? trigger.current : addButton.current /* 조건에 맞춰 대상을 선택한다 */
        target?.focus({ preventScroll: true }) /* 대상을 StackRegistryControls 처리에 사용한다 */
      }) /* StackRegistryControls의 처리 범위를 닫는다 */
    }} />}{/* StackRegistryControls의 처리 범위를 닫는다 */}
  </> /* 스택 설정에서 여러 요소를 추가 태그 없이 묶는다 */
} /* StackRegistryControls의 처리 범위를 닫는다 */

function StackRegistryDialog({ task, canHide, onClose, onSaved }: { /* 스택 설정의 StackRegistryDialog을 화면에 구성한다 */
  task: Task; canHide: boolean; onClose: () => void; onSaved: (id?: string, visibilityChanged?: boolean) => void /* 작업 항목에 대응하는 값을 지정한다 */
}) { /* StackRegistryDialog의 처리 단계를 마친다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */
  const request = useRef<AbortController | null>(null) /* 렌더링 사이에 요청을 보관할 참조를 만든다 */
  const id = useId() /* 스택 설정에서 ID를 관리할 훅을 호출한다 */
  const [displayName, setDisplayName] = useState(task.kind === 'settings' ? task.stack.display_name : '') /* 표시 이름을 화면 상태로 두고 갱신 함수를 받는다 */
  const [region, setRegion] = useState('') /* 리전을 화면 상태로 두고 갱신 함수를 받는다 */
  const [template, setTemplate] = useState('') /* 템플릿을 화면 상태로 두고 갱신 함수를 받는다 */
  const [vpcId, setVpcId] = useState('') /* VPC ID를 화면 상태로 두고 갱신 함수를 받는다 */
  const [regions, setRegions] = useState<Lookup<string>>({}) /* 리전 목록을 화면 상태로 두고 갱신 함수를 받는다 */
  const [templates, setTemplates] = useState<Lookup<VpcTemplate>>({}) /* templates을 화면 상태로 두고 갱신 함수를 받는다 */
  const [discoveryResult, setDiscovery] = useState<Lookup<DiscoveredVpc> & { region?: string }>({}) /* discoveryResult을 화면 상태로 두고 갱신 함수를 받는다 */
  const [catalogRetry, setCatalogRetry] = useState(0) /* catalogRetry를 화면 상태로 두고 갱신 함수를 받는다 */
  const [discoveryRetry, setDiscoveryRetry] = useState(0) /* discoveryRetry를 화면 상태로 두고 갱신 함수를 받는다 */
  const [saving, setSaving] = useState(false) /* saving을 화면 상태로 두고 갱신 함수를 받는다 */
  const [error, setError] = useState('') /* 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const discovering = task.kind === 'connect' /* AWS에서 기존 VPC를 조회할 때만 사용한다 */
  const registering = task.kind === 'register' || discovering /* 두 등록 화면에서 이름과 리전을 받는다 */
  const stack = task.kind === 'settings' ? task.stack : undefined /* 스택 값을 결정할 조건을 비교한다 */
  const canAttach = stack?.vpc_mode === 'existing' && stack.terraform_available === false && !stack.configuration_id /* canAttach 값을 결정할 조건을 비교한다 */
  const discovery = discoveryResult.region === region ? discoveryResult : {} /* discovery 값을 결정할 조건을 비교한다 */

  useEffect(() => { /* 스택 설정 상태와 외부 동작을 동기화한다 */
    if (dialog.current && !dialog.current.open) dialog.current.showModal() /* dialog.current 조건에 따라 스택 설정 처리를 나눈다 */
    return () => request.current?.abort() /* 이전 스택 설정 요청을 중단한다 */
  }, []) /* 스택 설정에서 같은 작업을 매번 다시 만들지 않는다 */

  useEffect(() => { /* 스택 설정 상태와 외부 동작을 동기화한다 */
    if (!registering) return /* 설정 변경은 스택의 기존 리전을 유지한다 */
    const controller = new AbortController() /* 대화상자를 닫으면 조회를 중단한다 */
    const { signal } = controller /* 이전 조회가 현재 선택을 덮어쓰지 않게 한다 */
    setRegions({}) /* 다시 조회하는 동안 저장을 막는다 */
    void readVpcRegions(signal, !discovering).then((values) => { /* 새 스택은 AWS 로그인 없이도 리전을 선택한다 */
      if (signal.aborted) return /* 닫힌 대화상자 응답은 버린다 */
      setRegions({ values }) /* 서버에서 검증 가능한 리전만 보여준다 */
      setRegion((current) => values.includes(current) ? current : values[0] ?? '') /* 기존 선택 또는 관리 VM 기본 리전을 사용한다 */
    }).catch((error: Error) => { if (!signal.aborted) setRegions({ error: error.message }) }) /* 리전 조회 실패를 알린다 */
    return () => controller.abort() /* 다음 요청 전에 이전 요청을 취소한다 */
  }, [catalogRetry, registering, discovering]) /* 연결 방식과 재시도에 따라 갱신한다 */

  useEffect(() => { /* 관측 전용 VPC에 연결할 수 있는 구성만 별도로 조회한다 */
    if (!canAttach) return /* 새 스택의 폴더는 인프라 구성에서 조회한다 */
    const controller = new AbortController() /* 기존 VPC 설정 화면의 요청을 관리한다 */
    const { signal } = controller /* 대화상자를 닫으면 취소한다 */
    void readVpcTemplates(signal).then((values) => { /* 스택 설정 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
      if (!signal.aborted) setTemplates({ values }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    }).catch((error: Error) => { if (!signal.aborted) setTemplates({ error: error.message }) }) /* 스택 설정 비동기 요청이 실패한 경우를 처리한다 */
    return () => controller.abort() /* 이전 스택 설정 요청을 중단한다 */
  }, [catalogRetry, canAttach]) /* 스택 설정에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 스택 설정 상태와 외부 동작을 동기화한다 */
    if (!discovering || !region) return /* discovering 조건이 성립하지 않는 경우를 처리한다 */
    const controller = new AbortController() /* 스택 설정 요청을 취소할 제어 객체를 만든다 */
    const { signal } = controller /* 스택 설정의 신호를 정한다 */
    void discoverVpcs(region, signal).then((values) => { /* 스택 설정 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
      if (!signal.aborted) setDiscovery({ region, values }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    }).catch((error: Error) => { if (!signal.aborted) setDiscovery({ region, error: error.message }) }) /* 스택 설정 비동기 요청이 실패한 경우를 처리한다 */
    return () => controller.abort() /* 이전 스택 설정 요청을 중단한다 */
  }, [discovering, discoveryRetry, region]) /* 스택 설정에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  function resetDiscovery() { /* 스택 설정에서 discovery를 초기화한다 */
    setVpcId('') /* VPC ID를 새 상태로 갱신한다 */
    setDiscovery({}) /* Discovery를 새 상태로 갱신한다 */
    setError('') /* 오류를 새 상태로 갱신한다 */
  } /* resetDiscovery의 처리 범위를 닫는다 */

  const compatible = templates.values?.filter(({ vpc_modes }) => vpc_modes.includes('existing')) ?? [] /* compatible 조건에 맞는 항목만 남긴다 */
  const chosenTemplate = compatible.find(({ id: templateId }) => templateId === template) /* chosenTemplate 조건을 만족하는 항목을 찾는다 */
  const chosenVpc = discovery.values?.find((vpc) => vpc.vpc_id === vpcId && !vpc.already_registered) /* chosenVpc 조건을 만족하는 항목을 찾는다 */
  const name = displayName.trim() /* trim 호출 결과를 이름 값으로 사용한다 */
  const validName = Boolean(name && [...name].length <= 80) /* 유효한 이름 값을 결정할 조건을 비교한다 */
  const nameChanged = stack && name !== stack.display_name /* 이름 변경된 값을 결정할 조건을 비교한다 */
  const templateValid = !template || Boolean(chosenTemplate) /* 템플릿 유효한 값을 결정할 조건을 비교한다 */
  const canSave = validName && templateValid && (stack ? Boolean(nameChanged || chosenTemplate) /* canSave 값을 결정할 조건을 비교한다 */
    : Boolean(regions.values?.includes(region) && (!discovering || chosenVpc))) /* 스택 설정 조건이 거짓일 때 사용할 값을 정한다 */

  function close() { /* 스택 설정에서 close 작업을 처리한다 */
    dialog.current?.close() /* 대화상자를 close 처리에 사용한다 */
    onClose() /* 스택 설정에서 onClose를 호출한다 */
  } /* close의 처리 범위를 닫는다 */

  async function save( /* 스택 설정에서 save 작업을 처리한다 */
    action: (signal: AbortSignal) => Promise<string | undefined>, fallback: string, visibilityChanged = false, /* 작업 호출에 필요한 인수를 정한다 */
  ) { /* save 본문에서 앞서 받은 입력을 사용한다 */
    if (request.current) return /* request.current 조건에 따라 스택 설정 처리를 나눈다 */
    const controller = new AbortController() /* 스택 설정 요청을 취소할 제어 객체를 만든다 */
    request.current = controller /* 스택 설정의 request.current을 정한다 */
    setSaving(true) /* Saving을 새 상태로 갱신한다 */
    setError('') /* 오류를 새 상태로 갱신한다 */
    try { /* 스택 설정 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const preferred = await action(controller.signal) /* 비동기 작업을 마친 뒤 preferred를 받는다 */
      if (controller.signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
      onSaved(preferred, visibilityChanged) /* 스택 설정에서 onSaved를 호출한다 */
      close() /* 스택 설정에서 close를 호출한다 */
    } catch (error) { /* 스택 설정에서 처리 중 발생한 오류를 받아 처리한다 */
      if (!controller.signal.aborted) setError(error instanceof Error ? error.message : fallback) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    } finally { /* 스택 설정 성공 여부와 관계없이 마무리한다 */
      if (request.current === controller) { /* request.current 값이 비교 기준과 일치하는지 확인한다 */
        request.current = null /* request.current 값이 아직 없음을 나타낸다 */
        if (!controller.signal.aborted) setSaving(false) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } /* save의 처리 범위를 닫는다 */
    } /* save의 처리 범위를 닫는다 */
  } /* save의 처리 범위를 닫는다 */

  function submit(event: FormEvent<HTMLFormElement>) { /* 이벤트를 받아 스택 설정의 submit 작업을 처리한다 */
    event.preventDefault() /* 스택 설정에서 preventDefault을 호출한다 */
    if (!canSave || task.kind === 'hidden') return /* 유효한 스택 설정만 저장한다 */
    void save(async (signal) => { /* 중복 제출 방지와 오류 표시를 공유한다 */
      let saved: ManagedStack /* 등록 또는 수정한 스택의 응답을 검증한다 */
      if (task.kind === 'settings') { /* 이미 등록한 스택의 리전과 ID를 그대로 둔다 */
        saved = await updateStack(task.stack.stack_id, { /* 변경한 설정만 전송한다 */
          display_name: nameChanged ? name : undefined, /* 표시 이름만 바꿔도 연결한 폴더는 유지된다 */
          configuration_id: chosenTemplate?.id, /* 관측 전용 VPC에 호환 구성을 연결하는 경우다 */
        }, signal) /* 설정 저장 요청은 대화상자와 함께 취소한다 */
      } else if (task.kind === 'connect') { /* 기존 VPC를 직접 고른 경우만 연결한다 */
        if (!chosenVpc) throw new Error('연결할 VPC를 선택하세요.') /* 조회 결과가 바뀌면 연결을 중단한다 */
        saved = await registerStack({ display_name: name, region, vpc_mode: 'existing', vpc_id: chosenVpc.vpc_id }, signal) /* 선택한 VPC로 범위를 한정한다 */
      } else { /* 새 스택의 ID와 상태는 서버가 준비한다 */
        saved = await registerStack({ display_name: name, region }, signal) /* Terraform 폴더는 인프라 구성에서 고른다 */
      } /* 등록 결과는 같은 방식으로 처리한다 */
      if (!saved?.stack_id || (task.kind === 'settings' && saved.stack_id !== task.stack.stack_id)) { /* 스택 설정의 스택 식별자 조건을 검사한다 */
        throw new Error('저장한 스택을 확인하지 못했습니다. AWS 환경 목록을 다시 확인하세요.') /* 스택 설정 오류를 호출한 곳에 전달한다 */
      } /* submit의 처리 범위를 닫는다 */
      return registering ? saved.stack_id : undefined /* 스택 설정 처리 결과를 호출부에 반환한다 */
    }, '스택 설정을 저장하지 못했습니다.') /* submit의 처리 단계를 마친다 */
  } /* submit의 처리 범위를 닫는다 */

  function changeVisibility(stackId: string, hidden: boolean) { /* 스택 ID, hidden을 받아 스택 설정의 changeVisibility 작업을 처리한다 */
    void save(async (signal) => { /* 스택 설정 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
      await setStackHidden(stackId, hidden, signal) /* 스택 설정에서 setStackHidden을 호출한다 */
      return undefined /* 스택 설정 결과가 없음을 반환한다 */
    }, hidden ? '스택을 숨기지 못했습니다.' : '스택을 다시 표시하지 못했습니다.', true) /* changeVisibility의 처리 단계를 마친다 */
  } /* changeVisibility의 처리 범위를 닫는다 */

  const title = task.kind === 'hidden' ? '숨긴 스택' : discovering ? '기존 VPC 연결' : registering ? '스택 추가' : '스택 설정' /* 제목 값을 결정할 조건을 비교한다 */
  const showVpcChoices = discovering && (Boolean(region) || (!regions.values && !regions.error))
  const catalogError = regions.error || templates.error /* 카탈로그 오류 값을 결정할 조건을 비교한다 */

  return <Dialog className={discovering ? 'console-source-dialog console-vpc-dialog' : 'console-source-dialog console-stack-dialog'}
    ref={dialog} aria-labelledby={id + '-title'} /* 스택 설정에서 Dialog을 렌더링한다 */
    dismissBlocked={saving} onCancel={(event) => { event.preventDefault(); close() }}>{/* dismissBlocked를 하위 컴포넌트에 전달한다 */}
    <header className="console-source-header">{/* 스택 설정 머리글을 배치한다 */}
      <div><h2 id={id + '-title'}>{title}</h2>{/* 스택 설정 영역을 배치한다 */}
        {stack && <p className="subtle"><code>{stack.region}</code>{stack.vpc_id && <> · <code>{stack.vpc_id}</code></>}</p>}</div>{/* 표시 조건에 맞는 스택 설정 내용만 렌더링한다 */}
      <button type="button" className="console-close" aria-label="닫기" disabled={saving} onClick={close}>{/* 스택 설정 작업 버튼을 화면에 배치한다 */}
        <X size={19} aria-hidden="true" />{/* 스택 설정의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      </button>{/* 스택 설정 버튼을 닫는다 */}
    </header>{/* 스택 설정 머리글을 닫는다 */}
    {task.kind === 'hidden' ? <div className="console-source-body">{/* 표시 조건에 맞는 스택 설정 내용만 렌더링한다 */}
      <ul className="console-hidden-vpcs">{/* 스택 설정 목록을 배치한다 */}
        {task.stacks.map((item) => <li key={item.stack_id}>{/* task.stacks을 순서대로 화면에 표시한다 */}
          <span><strong>{item.display_name}</strong>{/* item.display_name를 문구에 표시한다 */}
            <small className="mono">{item.region}{item.vpc_id && ' · ' + item.vpc_id}</small>{/* item.region을 보조 설명에 표시한다 */}
          </span>{/* 스택 설정 문구를 닫는다 */}
          <button type="button" className="btn btn-outline ops-button" disabled={saving} /* 스택 설정 작업 버튼을 화면에 배치한다 */
            aria-label={item.display_name + ' 목록에 다시 표시'} onClick={() => changeVisibility(item.stack_id, false)}>다시 표시</button>{/* 스택 설정에서 보조 기기가 읽을 이름을 지정한다 */}
        </li>)}{/* 스택 설정 목록 항목을 닫는다 */}
      </ul>{/* 스택 설정 목록을 닫는다 */}
      {error && <p className="console-destroy-state is-error" role="alert">{error}</p>}{/* 표시 조건에 맞는 스택 설정 내용만 렌더링한다 */}
    </div> : <form className="console-source-body" onSubmit={submit}>{/* 스택 설정 영역을 닫는다 */}
      <fieldset className="console-stack-fields" disabled={saving}>{/* 스택 설정 fieldset을 배치한다 */}
        <div className="console-stack-fields-identity">{/* 스택 설정 영역을 배치한다 */}
          <label className="console-stack-field">표시 이름
            <input value={displayName} placeholder={registering ? '예: 개발 환경' : undefined} autoFocus /* 1행 스택 설정 입력 안내를 배치한다 · 스택 설정 입력란을 배치한다 */
              required onChange={(event) => { setDisplayName(event.currentTarget.value); setError('') }} />{/* 스택 설정에서 사용할 콜백의 입력과 동작을 지정한다 */}
          </label>{/* 스택 설정 입력 안내를 닫는다 */}
          {registering && <label className="console-stack-field">AWS 리전
            <select value={region} disabled={!regions.values?.length} onChange={(event) => { /* 1행 라벨, 스택을 스택 설정 본문에 포함한다 · 스택 설정 선택 목록을 배치한다 */
              setRegion(event.currentTarget.value); resetDiscovery() /* 리전을 새 상태로 갱신한다 */
            }}>{/* StackRegistryDialog의 처리 범위를 닫는다 */}
              {!regions.values?.length && <option value="">{regions.error ? '리전 조회 실패' : regions.values ? '선택 가능한 리전 없음' : '리전 불러오는 중'}</option>}{/* 표시 조건에 맞는 스택 설정 내용만 렌더링한다 */}
              {regions.values?.map((value) => <option key={value} value={value}>{value}</option>)}{/* 표시 조건에 맞는 스택 설정 내용만 렌더링한다 */}
            </select>{/* 스택 설정 선택 목록을 닫는다 */}
          </label>}{/* 스택 설정 입력 안내를 닫는다 */}
        </div>{/* 스택 설정 영역을 닫는다 */}
        {name && !validName && <p className="subtle" role="status">표시 이름은 80자까지 입력하세요.</p>}{/* 표시 조건에 맞는 스택 설정 내용만 렌더링한다 */}
        {showVpcChoices && <div className="console-vpc-choices">
          <div className="console-vpc-heading">
            <span id={id + '-vpc-title'}>연결할 VPC</span>
            <button className="btn btn-text ops-button" type="button" aria-label="VPC 다시 조회"
              disabled={!discovery.values && !discovery.error} onClick={() => {
                resetDiscovery(); setDiscoveryRetry((previous) => previous + 1)
              }}>
              <RefreshCw size={16} aria-hidden="true" />다시 조회
            </button>
          </div>
          {discovery.error ? <p role="alert">{discovery.error}</p>
            : !discovery.values ? <LoadingRows count={5} label={region ? '이 리전의 VPC를 불러오는 중입니다.' : '리전을 불러오는 중입니다.'} />
              : !discovery.values.length ? <p className="subtle">이 리전에 조회된 VPC가 없습니다.</p>
                : <div className="console-vpc-results" role="radiogroup" aria-labelledby={id + '-vpc-title'}>
                  {discovery.values.map((vpc) => <label key={vpc.vpc_id} className="console-vpc-option">
                    <input type="radio" name={id + '-vpc'} value={vpc.vpc_id} checked={vpcId === vpc.vpc_id}
                      disabled={vpc.already_registered} onChange={() => { setVpcId(vpc.vpc_id); setError('') }} />
                    <strong>{vpc.name || vpc.vpc_id}</strong>
                    {/* 이름이 없는 VPC는 위에 ID를 한 번만 표시한다. ID와 CIDR은 각각 한 덩어리로 줄을 바꾼다. */}
                    {(vpc.name || vpc.cidr_block) && <small className="console-vpc-meta mono">
                      {vpc.name && <span>{vpc.vpc_id}</span>}
                      {vpc.cidr_block && <span>{vpc.cidr_block}</span>}
                    </small>}
                    {vpc.already_registered && <small className="console-vpc-linked">연결됨</small>}
                  </label>)}
                </div>}
        </div>}
        {task.kind === 'register' && <p className="subtle">Terraform 폴더는 스택을 만든 뒤 인프라 구성에서 선택하세요.</p>}{/* 다음 단계 안내 */}
        {canAttach && <>{/* 기존 관측 전용 스택의 설정을 보존한다 */}
          <label className="console-stack-field">Terraform 구성 연결{/* 관측 전용 VPC에 호환 구성을 연결한다 */}
            <select value={template} disabled={!compatible.length} onChange={(event) => { /* 스택 설정 선택 목록을 배치한다 */
              setTemplate(event.currentTarget.value); setError('') /* 템플릿을 새 상태로 갱신한다 */
            }}>{/* StackRegistryDialog의 처리 범위를 닫는다 */}
              <option value="">{compatible.length ? '관측 전용 유지' /* 스택 설정 선택지를 배치한다 */
                : templates.error ? '구성 조회 실패' /* 스택 설정 조건이 거짓일 때 사용할 값을 정한다 */
                  : templates.values ? '호환 구성 없음' : '구성 불러오는 중'}</option>{/* 스택 설정 조건이 거짓일 때 사용할 값을 정한다 */}
              {compatible.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}{/* compatible를 순서대로 화면에 표시한다 */}
            </select>{/* 스택 설정 선택 목록을 닫는다 */}
          </label>{/* 스택 설정 입력 안내를 닫는다 */}
          {!template && <p className="subtle">관측 전용에서는 기존 AWS 리소스를 조회합니다.</p>}{/* 기존 연결을 유지하는 경우를 설명한다 */}
        </>}{/* 스택 설정에서 여러 요소를 추가 태그 없이 묶는다 */}
      </fieldset>{/* 스택 설정 fieldset을 닫는다 */}
      {catalogError && <div>{/* 표시 조건에 맞는 스택 설정 내용만 렌더링한다 */}
        <p role="alert">{[regions.error, templates.error].filter(Boolean).join(' ')}</p>{/* 스택 설정 오류를 보조 기기에도 즉시 알린다 */}
        <button className="btn btn-text ops-button" type="button" disabled={saving} onClick={() => { /* 스택 설정 작업 버튼을 화면에 배치한다 */
          setRegions((previous) => previous.error ? {} : previous) /* 리전 목록을 새 상태로 갱신한다 */
          setTemplates((previous) => previous.error ? {} : previous) /* Templates을 새 상태로 갱신한다 */
          setCatalogRetry((previous) => previous + 1) /* CatalogRetry를 새 상태로 갱신한다 */
        }}>목록 다시 불러오기</button>{/* StackRegistryDialog의 처리 단계를 마친다 */}
      </div>}{/* 스택 설정 영역을 닫는다 */}
      {error && <p className="console-destroy-state is-error" role="alert">{error}</p>}{/* 표시 조건에 맞는 스택 설정 내용만 렌더링한다 */}
      <footer className="inventory-actions console-stack-dialog-actions">{/* 스택 설정 바닥글을 배치한다 */}
        {stack && canHide && <button className="btn btn-outline ops-button console-stack-hide" type="button" /* 표시 조건에 맞는 스택 설정 내용만 렌더링한다 */
          disabled={saving} onClick={() => changeVisibility(stack.stack_id, true)}>목록에서 숨기기</button>}{/* 스택 설정에서 조작을 막을 조건을 지정한다 */}
        <button className="btn btn-outline ops-button" type="button" disabled={saving} onClick={close}>취소</button>{/* ‘취소’ 버튼을 표시한다 */}
        <button className="btn btn-solid ops-button" type="submit" disabled={!canSave || saving} aria-busy={saving}>{/* 스택 설정 작업 버튼을 화면에 배치한다 */}
          {saving ? '저장 중' : discovering ? 'VPC 연결' : registering ? '스택 생성' : '저장'}{/* 수행할 작업에 맞춰 표시한다 */}
        </button>{/* 스택 설정 버튼을 닫는다 */}
      </footer>{/* 스택 설정 바닥글을 닫는다 */}
    </form>}{/* 스택 설정 입력 양식을 닫는다 */}
  </Dialog> /* 스택 설정 Dialog을 닫는다 */
} /* StackRegistryDialog의 처리 범위를 닫는다 */
