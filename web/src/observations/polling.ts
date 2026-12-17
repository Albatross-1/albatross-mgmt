// Let a tab returning directly to another menu unmount its old reads first.
export function watchVisibility(notify: (visible: boolean) => void) { /* 주기적 조회에서 visibility를 감시한다 */
  if (typeof document === 'undefined') return () => {} /* 주기적 조회에서 값의 자료형이 맞는지 확인한다 */
  let timer: number | undefined /* let을 watchVisibility 처리에 사용한다 */
  function changed() { /* 주기적 조회에서 changed 작업을 처리한다 */
    window.clearTimeout(timer) /* 기존 주기적 조회 예약을 취소해 중복 실행을 막는다 */
    if (document.hidden) notify(false) /* document.hidden 조건에 따라 주기적 조회 처리를 나눈다 */
    else timer = window.setTimeout(() => notify(!document.hidden), 150) /* 앞의 조건이 맞지 않을 때 적용할 값을 선택한다 */
  } /* changed의 처리 범위를 닫는다 */
  document.addEventListener('visibilitychange', changed) /* 주기적 조회에서 처리할 브라우저 이벤트를 등록한다 */
  return () => { /* 주기적 조회 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
    window.clearTimeout(timer) /* 기존 주기적 조회 예약을 취소해 중복 실행을 막는다 */
    document.removeEventListener('visibilitychange', changed) /* 더 이상 필요 없는 주기적 조회 이벤트 연결을 해제한다 */
  } /* watchVisibility의 처리 범위를 닫는다 */
} /* watchVisibility의 처리 범위를 닫는다 */

// A burst of refreshes schedules one follow-up. Hide/stop cancels reads only.
// A read that ignores cancellation cannot update a subsequent polling session.
export function startPolling(read: (signal: AbortSignal) => Promise<number | undefined>) { /* 주기적 조회에서 polling을 시작한다 */
  const page = typeof document === 'undefined' ? undefined : document /* 페이지 값을 결정할 조건을 비교한다 */
  let controller: AbortController | undefined /* let을 startPolling 처리에 사용한다 */
  let timer: number | undefined /* let을 startPolling 처리에 사용한다 */
  let refreshPending = false /* refreshPending을 거짓으로 설정한다 */
  let stopped = false /* stopped를 거짓으로 설정한다 */

  async function refresh() { /* 주기적 조회에서 refresh 작업을 처리한다 */
    if (stopped || page?.hidden) return /* stopped 조건에 따라 주기적 조회 처리를 나눈다 */
    if (controller) { /* 제어 객체 조건에 따라 주기적 조회 처리를 나눈다 */
      refreshPending = true /* refreshPending을 참으로 설정한다 */
      return /* 주기적 조회 처리를 여기서 끝낸다 */
    } /* refresh의 처리 범위를 닫는다 */
    window.clearTimeout(timer) /* 기존 주기적 조회 예약을 취소해 중복 실행을 막는다 */
    const current = new AbortController() /* 주기적 조회 요청을 취소할 제어 객체를 만든다 */
    controller = current /* 주기적 조회의 제어 객체를 정한다 */
    let delay: number | undefined /* let을 refresh 처리에 사용한다 */
    try { /* 주기적 조회 작업 중 발생할 예외를 이 범위에서 처리한다 */
      delay = await read(current.signal) /* 비동기 작업을 마친 뒤 delay를 받는다 */
    } finally { /* 주기적 조회 성공 여부와 관계없이 마무리한다 */
      if (controller === current) { /* 제어 객체 값이 비교 기준과 일치하는지 확인한다 */
        controller = undefined /* 제어 객체 값이 아직 없음을 나타낸다 */
        if (refreshPending) { /* refreshPending 조건에 따라 주기적 조회 처리를 나눈다 */
          refreshPending = false /* refreshPending을 거짓으로 설정한다 */
          void refresh() /* 주기적 조회 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
        } else if (delay !== undefined) { /* delay 값이 있는지 확인한다 */
          timer = window.setTimeout(refresh, delay) /* 타이머 타이머로 다음 처리를 예약한다 */
        } /* refresh의 처리 범위를 닫는다 */
      } /* refresh의 처리 범위를 닫는다 */
    } /* refresh의 처리 범위를 닫는다 */
  } /* refresh의 처리 범위를 닫는다 */

  function pause() { /* 주기적 조회에서 pause 작업을 처리한다 */
    window.clearTimeout(timer) /* 기존 주기적 조회 예약을 취소해 중복 실행을 막는다 */
    refreshPending = false /* refreshPending을 거짓으로 설정한다 */
    controller?.abort() /* 이전 주기적 조회 요청을 중단한다 */
    controller = undefined /* 제어 객체 값이 아직 없음을 나타낸다 */
  } /* pause의 처리 범위를 닫는다 */
  const unsubscribe = watchVisibility((visible) => { /* unsubscribe 값을 결정할 조건을 비교한다 */
    if (visible) void refresh() /* 표시 여부 조건에 따라 주기적 조회 처리를 나눈다 */
    else pause() /* 앞의 조건이 맞지 않을 때 적용할 값을 선택한다 */
  }) /* startPolling의 처리 범위를 닫는다 */
  void refresh() /* 주기적 조회 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
  return { /* 주기적 조회 처리 결과를 호출부에 반환한다 */
    refresh: () => { void refresh() }, /* refresh 호출에 필요한 인수를 정한다 */
    stop: () => { /* stop 호출에 필요한 인수를 정한다 */
      stopped = true /* stopped를 참으로 설정한다 */
      unsubscribe() /* 주기적 조회에서 unsubscribe를 호출한다 */
      pause() /* 주기적 조회에서 pause를 호출한다 */
    }, /* startPolling의 처리 범위를 닫는다 */
  } /* startPolling의 처리 범위를 닫는다 */
} /* startPolling의 처리 범위를 닫는다 */

export const operationPollInterval = 800 /* 주기적 조회의 operationPollInterval을 정한다 */
export const idleRefreshMs = 30_000 /* 주기적 조회의 idleRefreshMs을 정한다 */
