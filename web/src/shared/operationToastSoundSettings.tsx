import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { playOperationToastSound } from './operationToastSound'
import type { OperationToast } from './operationToastState'

const storageKey = 'albatross-operation-toast-sounds'
type SoundSettings = {
  enabled: boolean
  setEnabled: (enabled: boolean) => void
  play: (status: OperationToast['status']) => void
}
const SoundContext = createContext<SoundSettings>({ enabled: false, setEnabled: () => {}, play: () => {} })

export function useOperationToastSound() {
  return useContext(SoundContext)
}

function readSetting() {
  try { return localStorage.getItem(storageKey) !== 'off' }
  catch { return true }
}

export function OperationToastSoundProvider({ children }: { children: ReactNode }) {
  const [enabled, setPreference] = useState(readSetting)
  const audio = useRef<AudioContext | null>(null)
  const enabledRef = useRef(enabled)

  const unlock = useCallback(async () => {
    if (!enabledRef.current || typeof AudioContext === 'undefined') return
    try {
      const context = audio.current ??= new AudioContext()
      if (context.state !== 'running' && context.state !== 'closed') await context.resume()
    } catch {
      // Browser sound restrictions must not affect the visual notification.
    }
  }, [])

  const play = useCallback((status: OperationToast['status']) => {
    const context = audio.current
    if (!enabledRef.current || document.hidden || context?.state !== 'running') return
    try { playOperationToastSound(context, status) }
    catch { /* Keep the toast visible if audio output is interrupted. */ }
  }, [])

  const setEnabled = useCallback((value: boolean) => {
    enabledRef.current = value
    setPreference(value)
    try { localStorage.setItem(storageKey, value ? 'on' : 'off') }
    catch { /* This tab retains the setting if storage is unavailable. */ }
    if (value) void unlock().then(() => play('success'))
  }, [play, unlock])

  useEffect(() => {
    function activate(event: Event) {
      if (event.isTrusted && audio.current?.state !== 'running') void unlock()
    }
    function refresh(event: StorageEvent) {
      if (event.key !== storageKey && event.key !== null) return
      const current = readSetting()
      enabledRef.current = current
      setPreference(current)
    }
    document.addEventListener('click', activate, { capture: true })
    window.addEventListener('storage', refresh)
    return () => {
      document.removeEventListener('click', activate, { capture: true })
      window.removeEventListener('storage', refresh)
      const context = audio.current
      audio.current = null
      if (context && context.state !== 'closed') void context.close().catch(() => {})
    }
  }, [unlock])

  return <SoundContext.Provider value={{ enabled, setEnabled, play }}>{children}</SoundContext.Provider>
}
