import type { OperationToast } from './operationToastState'

type Tone = { frequency: number; offset: number; duration: number; level: number }
const sounds = {
  pending: [{ frequency: 587.33, offset: 0, duration: .11, level: .065 }],
  success: [{ frequency: 659.25, offset: 0, duration: .14, level: .085 },
    { frequency: 783.99, offset: .078, duration: .16, level: .075 }],
  error: [{ frequency: 523.25, offset: 0, duration: .14, level: .085 },
    { frequency: 415.30, offset: .084, duration: .16, level: .079 }],
} satisfies Record<OperationToast['status'], Tone[]>

export function playOperationToastSound(audio: BaseAudioContext, status: OperationToast['status']) {
  const start = audio.currentTime + .008
  const silence = .0001
  for (const { frequency, offset, duration, level } of sounds[status]) {
    const oscillator = audio.createOscillator()
    const gain = audio.createGain()
    const at = start + offset
    oscillator.type = 'sine'
    oscillator.frequency.setValueAtTime(frequency, at)
    gain.gain.setValueAtTime(silence, at)
    gain.gain.linearRampToValueAtTime(level, at + .018)
    gain.gain.exponentialRampToValueAtTime(silence, at + duration)
    oscillator.connect(gain).connect(audio.destination)
    oscillator.onended = () => { oscillator.disconnect(); gain.disconnect() }
    oscillator.start(at)
    oscillator.stop(at + duration)
  }
}
