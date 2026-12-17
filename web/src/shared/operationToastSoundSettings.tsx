import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react' /* 알림음 설정에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { playOperationToastSound } from './operationToastSound' /* 알림음 설정에 필요한 operationToastSound 모듈을 불러온다 */
import type { OperationToast } from './operationToastState' /* operationToastState에서 타입 정보만 가져온다 */

const storageKey = 'albatross-operation-toast-sounds' /* 알림음 설정의 저장소 키를 정한다 */
type SoundSettings = { /* 알림음 설정에서 사용할 SoundSettings 타입을 정의한다 */
  enabled: boolean /* 사용 여부 항목에 대응하는 값을 지정한다 */
  setEnabled: (enabled: boolean) => void /* setEnabled 호출에 필요한 인수를 정한다 */
  play: (status: OperationToast['status']) => void /* play 호출에 필요한 인수를 정한다 */
} /* SoundSettings의 처리 범위를 닫는다 */
const SoundContext = createContext<SoundSettings>({ enabled: false, setEnabled: () => {}, play: () => {} }) /* SoundContext 값을 결정할 조건을 비교한다 */

export function useOperationToastSound() { /* 알림음 설정에서 operation_toast_sound를 관리한다 */
  return useContext(SoundContext) /* useContext 호출 결과를 반환한다 */
} /* useOperationToastSound의 처리 범위를 닫는다 */

function readSetting() { /* 알림음 설정에서 setting을 읽는다 */
  try { return localStorage.getItem(storageKey) !== 'off' } /* 알림음 설정 작업 중 발생할 예외를 이 범위에서 처리한다 */
  catch { return true } /* 알림음 설정에서 처리 중 발생한 오류를 받아 처리한다 */
} /* readSetting의 처리 범위를 닫는다 */

export function OperationToastSoundProvider({ children }: { children: ReactNode }) { /* 알림음 설정의 OperationToastSoundProvider을 화면에 구성한다 */
  const [enabled, setPreference] = useState(readSetting) /* 사용 여부를 화면 상태로 두고 갱신 함수를 받는다 */
  const audio = useRef<AudioContext | null>(null) /* 렌더링 사이에 audio를 보관할 참조를 만든다 */
  const enabledRef = useRef(enabled) /* 렌더링 사이에 사용 여부 참조를 보관할 참조를 만든다 */

  const unlock = useCallback(async () => { /* unlock 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
    if (!enabledRef.current || typeof AudioContext === 'undefined') return /* enabledRef.current 값이 있는지 확인한다 */
    try { /* 알림음 설정 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const context = audio.current ??= new AudioContext() /* 알림음 설정의 문맥을 정한다 */
      if (context.state !== 'running' && context.state !== 'closed') await context.resume() /* context.state 값이 비교 기준과 일치하는지 확인한다 */
    } catch { /* 알림음 설정에서 처리 중 발생한 오류를 받아 처리한다 */
      // Browser sound restrictions must not affect the visual notification.
    } /* OperationToastSoundProvider의 처리 범위를 닫는다 */
  }, []) /* 알림음 설정에서 같은 작업을 매번 다시 만들지 않는다 */

  const play = useCallback((status: OperationToast['status']) => { /* play 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
    const context = audio.current /* 알림음 설정의 문맥을 정한다 */
    if (!enabledRef.current || document.hidden || context?.state !== 'running') return /* enabledRef.current 값이 비교 기준과 일치하는지 확인한다 */
    try { playOperationToastSound(context, status) } /* 알림음 설정 작업 중 발생할 예외를 이 범위에서 처리한다 */
    catch { /* Keep the toast visible if audio output is interrupted. */ } /* 알림음 설정에서 처리 중 발생한 오류를 받아 처리한다 */
  }, []) /* 알림음 설정에서 같은 작업을 매번 다시 만들지 않는다 */

  const setEnabled = useCallback((value: boolean) => { /* setEnabled 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
    enabledRef.current = value /* 알림음 설정의 enabledRef.current을 정한다 */
    setPreference(value) /* Preference를 새 상태로 갱신한다 */
    try { localStorage.setItem(storageKey, value ? 'on' : 'off') } /* 알림음 설정 작업 중 발생할 예외를 이 범위에서 처리한다 */
    catch { /* This tab retains the setting if storage is unavailable. */ } /* 알림음 설정에서 처리 중 발생한 오류를 받아 처리한다 */
    if (value) void unlock().then(() => play('success')) /* 값 조건에 따라 알림음 설정 처리를 나눈다 */
  }, [play, unlock]) /* 알림음 설정에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 알림음 설정 상태와 외부 동작을 동기화한다 */
    function activate(event: Event) { /* 이벤트를 받아 알림음 설정의 activate 작업을 처리한다 */
      if (event.isTrusted && audio.current?.state !== 'running') void unlock() /* event.isTrusted 값이 비교 기준과 일치하는지 확인한다 */
    } /* activate의 처리 범위를 닫는다 */
    function refresh(event: StorageEvent) { /* 이벤트를 받아 알림음 설정의 refresh 작업을 처리한다 */
      if (event.key !== storageKey && event.key !== null) return /* event.key 값이 비교 기준과 일치하는지 확인한다 */
      const current = readSetting() /* readSetting 호출 결과를 현재 값으로 사용한다 */
      enabledRef.current = current /* 알림음 설정의 enabledRef.current을 정한다 */
      setPreference(current) /* Preference를 새 상태로 갱신한다 */
    } /* refresh의 처리 범위를 닫는다 */
    document.addEventListener('click', activate, { capture: true }) /* 알림음 설정에서 처리할 브라우저 이벤트를 등록한다 */
    window.addEventListener('storage', refresh) /* 알림음 설정에서 처리할 브라우저 이벤트를 등록한다 */
    return () => { /* 알림음 설정 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
      document.removeEventListener('click', activate, { capture: true }) /* 더 이상 필요 없는 알림음 설정 이벤트 연결을 해제한다 */
      window.removeEventListener('storage', refresh) /* 더 이상 필요 없는 알림음 설정 이벤트 연결을 해제한다 */
      const context = audio.current /* 알림음 설정의 문맥을 정한다 */
      audio.current = null /* audio.current 값이 아직 없음을 나타낸다 */
      if (context && context.state !== 'closed') void context.close().catch(() => {}) /* 문맥 값이 비교 기준과 일치하는지 확인한다 */
    } /* OperationToastSoundProvider의 처리 범위를 닫는다 */
  }, [unlock]) /* 알림음 설정에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  return <SoundContext.Provider value={{ enabled, setEnabled, play }}>{children}</SoundContext.Provider> /* 알림음 설정에서 SoundContext.Provider을 렌더링한다 */
} /* OperationToastSoundProvider의 처리 범위를 닫는다 */
