import { managementFetch } from '../../api/client.ts' /* 스택 범위에 필요한 client.ts 모듈을 불러온다 */
import { useEffect, useRef, useState, useSyncExternalStore } from 'react' /* 스택 범위에 필요한 React 기능을 불러온다 */

export type ManagedStack = { /* 스택 범위에서 사용할 ManagedStack 타입을 정의한다 */
  stack_id: string /* 스택 ID 항목에 대응하는 값을 지정한다 */
  display_name: string /* 표시 이름 항목에 대응하는 값을 지정한다 */
  os: string | null /* os 항목에 대응하는 값을 지정한다 */
  project: string /* 프로젝트 항목에 대응하는 값을 지정한다 */
  region: string /* 리전 항목에 대응하는 값을 지정한다 */
  vpc_id: string | null /* VPC ID 항목에 대응하는 값을 지정한다 */
  vpc_mode?: 'pending' | 'new' | 'existing' | 'terraform' | null /* VPC 실행 모드 항목에 대응하는 값을 지정한다 */
  terraform_available?: boolean | null /* Terraform 가용 항목에 대응하는 값을 지정한다 */
  configuration_id?: string | null /* 구성 ID 항목에 대응하는 값을 지정한다 */
  alb_probes_configured?: boolean | null /* ALB 응답 검사 목록 설정 여부 항목에 대응하는 값을 지정한다 */
} /* ManagedStack의 처리 범위를 닫는다 */

const selectionEvent = 'albatross:stack' /* 스택 범위의 선택 정보 이벤트를 정한다 */

function subscribe(listener: () => void) { /* 리스너를 받아 스택 범위의 subscribe 작업을 처리한다 */
  window.addEventListener(selectionEvent, listener) /* 스택 범위에서 처리할 브라우저 이벤트를 등록한다 */
  window.addEventListener('popstate', listener) /* 스택 범위에서 처리할 브라우저 이벤트를 등록한다 */
  return () => { /* 스택 범위 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
    window.removeEventListener(selectionEvent, listener) /* 더 이상 필요 없는 스택 범위 이벤트 연결을 해제한다 */
    window.removeEventListener('popstate', listener) /* 더 이상 필요 없는 스택 범위 이벤트 연결을 해제한다 */
  } /* subscribe의 처리 범위를 닫는다 */
} /* subscribe의 처리 범위를 닫는다 */

function selectedStack() { /* 스택 범위에서 selectedStack 작업을 처리한다 */
  return new URLSearchParams(window.location.search).get('stack_id') ?? undefined /* 스택 범위 처리 결과를 호출부에 반환한다 */
} /* selectedStack의 처리 범위를 닫는다 */

function selectStack(stackId?: string) { /* 스택 범위에서 스택을 선택한다 */
  const url = new URL(window.location.href) /* 스택 범위의 URL을 정한다 */
  if (stackId) url.searchParams.set('stack_id', stackId) /* 스택 범위의 스택 식별자 조건을 검사한다 */
  else url.searchParams.delete('stack_id') /* 앞의 조건이 맞지 않을 때 적용할 값을 선택한다 */
  if (url.href !== window.location.href) { /* url.href 값이 비교 기준과 일치하는지 확인한다 */
    const current = url.hash.split('/') /* split 호출 결과를 현재 값으로 사용한다 */
    if (current[0] === '#incidents' || current[0] === '#reports') { /* 현재 값이 비교 기준과 일치하는지 확인한다 */
      url.hash = current[0] === '#reports' && current[1] === 'incident' ? '#reports/incident' : current[0] /* url.hash 값을 결정할 조건을 비교한다 */
    } /* selectStack의 처리 범위를 닫는다 */
    window.history.replaceState(null, '', url) /* 스택 범위에서 replaceState를 호출한다 */
    window.dispatchEvent(new Event(selectionEvent)) /* 스택 범위에서 dispatchEvent을 호출한다 */
  } /* selectStack의 처리 범위를 닫는다 */
} /* selectStack의 처리 범위를 닫는다 */

export function scopedApi(path: string, stackId = selectedStack()) { /* 경로, 스택 ID를 받아 스택 범위의 scopedApi 작업을 처리한다 */
  if (!stackId || __MGMT_ENV__ !== 'prod') return path /* 스택 ID 조건에 해당하면 여기서 결과를 반환한다 */
  const url = new URL(path, window.location.origin) /* 스택 범위의 URL을 정한다 */
  url.searchParams.set('stack_id', stackId) /* url.searchParams을 저장한다 */
  return url.pathname + url.search /* 스택 범위 처리 결과를 호출부에 반환한다 */
} /* scopedApi의 처리 범위를 닫는다 */

function isStackList(stacks: unknown): stacks is ManagedStack[] { /* 스택 범위에서 stack_list 조건을 확인한다 */
  return Array.isArray(stacks) && stacks.every((stack) => stack && typeof stack.stack_id === 'string' && /* isArray 호출 결과를 반환한다 */
    typeof stack.display_name === 'string' && typeof stack.project === 'string' && typeof stack.region === 'string') /* 스택 범위 값과 기대값을 비교한다 */
} /* isStackList의 처리 범위를 닫는다 */

export function useStackDirectory() { /* 스택 범위에서 스택 디렉터리를 관리한다 */
  const selected = useSyncExternalStore(subscribe, selectedStack) /* 스택 범위에서 선택한을 관리할 훅을 호출한다 */
  const [directory, setDirectory] = useState<{ /* 디렉터리를 화면 상태로 두고 갱신 함수를 받는다 */
    stacks: ManagedStack[]; hiddenStacks: ManagedStack[]; canHide: boolean /* 스택 목록 항목에 대응하는 값을 지정한다 */
    loading: boolean; registryAvailable: boolean; error?: string /* 로딩 여부 항목에 대응하는 값을 지정한다 */
  }>({ stacks: [], hiddenStacks: [], canHide: false, loading: true, registryAvailable: false }) /* useStackDirectory의 처리 단계를 마친다 */
  const requestedStack = useRef<string | undefined>(undefined) /* 렌더링 사이에 요청 스택을 보관할 참조를 만든다 */
  const [attempt, retry] = useState(0) /* attempt을 화면 상태로 두고 갱신 함수를 받는다 */
  useEffect(() => { /* 스택 범위 상태와 외부 동작을 동기화한다 */
    const controller = new AbortController() /* 스택 범위 요청을 취소할 제어 객체를 만든다 */
    async function load() { /* 스택 범위에서 load 작업을 처리한다 */
      try { /* 스택 범위 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const response = await managementFetch('/api/stacks', { signal: controller.signal }) /* 비동기 작업을 마친 뒤 응답을 받는다 */
        // The earlier, single-project API works without a stack query parameter.
        if (response.status === 404 || response.status === 405) { /* response.status 값이 비교 기준과 일치하는지 확인한다 */
          if (!controller.signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
            selectStack() /* 스택 범위에서 selectStack을 호출한다 */
            setDirectory({ stacks: [], hiddenStacks: [], canHide: false, loading: false, registryAvailable: false }) /* 디렉터리를 새 상태로 갱신한다 */
          } /* load의 처리 범위를 닫는다 */
          return /* 스택 범위 처리를 여기서 끝낸다 */
        } /* load의 처리 범위를 닫는다 */
        if (!response.ok) throw new Error('AWS 환경 목록을 불러오지 못했습니다.') /* HTTP 응답이 성공 범위인지 확인한다 */
        const payload: { stacks?: unknown; hidden_stacks?: unknown; default_stack_id?: string | null } | null = await response.json() /* 비동기 작업을 마친 뒤 전송 데이터를 받는다 */
        const registered = payload?.stacks /* 스택 범위의 등록된을 정한다 */
        const hidden = payload?.hidden_stacks ?? [] /* 스택 범위의 hidden을 정한다 */
        if (!isStackList(registered) || !isStackList(hidden)) { /* isStackList 조건이 성립하지 않는 경우를 처리한다 */
          throw new Error('AWS 환경 목록 응답을 확인하세요.') /* 스택 범위 오류를 호출한 곳에 전달한다 */
        } /* load의 처리 범위를 닫는다 */
        if (!controller.signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          const current = requestedStack.current ?? selectedStack() /* 스택 범위의 현재를 정한다 */
          const initial = registered.find((stack) => stack.stack_id === current) /* 초기 조건을 만족하는 항목을 찾는다 */
            ?? registered.find((stack) => stack.stack_id === payload?.default_stack_id) ?? registered[0] /* 스택 범위 조건이 참일 때 사용할 값을 정한다 */
          requestedStack.current = undefined /* requestedStack.current 값이 아직 없음을 나타낸다 */
          selectStack(initial?.stack_id) /* 스택 범위에서 selectStack을 호출한다 */
          setDirectory({ stacks: registered, hiddenStacks: hidden, loading: false, registryAvailable: true, /* 디렉터리를 새 상태로 갱신한다 */
            canHide: response.headers.get('X-Albatross-Stack-Visibility') === '1' }) /* canHide 항목에 대응하는 값을 지정한다 */
        } /* load의 처리 범위를 닫는다 */
      } catch (error) { /* 스택 범위에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!controller.signal.aborted) setDirectory((previous) => ({ ...previous, loading: false, /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          error: error instanceof Error ? error.message : 'AWS 환경 목록을 불러오지 못했습니다.' })) /* 오류 항목에 대응하는 값을 지정한다 */
      } /* load의 처리 범위를 닫는다 */
    } /* load의 처리 범위를 닫는다 */
    void load() /* 스택 범위 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
    return () => controller.abort() /* 이전 스택 범위 요청을 중단한다 */
  }, [attempt]) /* 스택 범위에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const active = directory.stacks.find((stack) => stack.stack_id === selected) /* 활성 조건을 만족하는 항목을 찾는다 */
  return { ...directory, active, select: selectStack, refresh: (stackId?: string) => { /* 스택 범위 처리 결과를 호출부에 반환한다 */
    if (stackId) requestedStack.current = stackId /* 스택 범위의 스택 식별자 조건을 검사한다 */
    setDirectory((previous) => ({ ...previous, loading: true, error: undefined })) /* 디렉터리를 새 상태로 갱신한다 */
    retry((previous) => previous + 1) /* 스택 범위에서 retry를 호출한다 */
  } } /* useStackDirectory의 처리 범위를 닫는다 */
} /* useStackDirectory의 처리 범위를 닫는다 */
