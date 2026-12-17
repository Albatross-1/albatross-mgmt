import type { OperationToast } from './operationToastState' /* operationToastState에서 타입 정보만 가져온다 */

type Tone = { frequency: number; offset: number; duration: number; level: number } /* 알림음에서 사용할 Tone 타입을 정의한다 */
const sounds = { /* 알림음의 sounds을 정한다 */
  pending: [{ frequency: 587.33, offset: 0, duration: .11, level: .065 }], /* 대기 중인 항목에 대응하는 값을 지정한다 */
  success: [{ frequency: 659.25, offset: 0, duration: .14, level: .085 }, /* 성공 여부 항목에 대응하는 값을 지정한다 */
    { frequency: 783.99, offset: .078, duration: .16, level: .075 }], /* frequency를 알림음 처리에 사용한다 */
  error: [{ frequency: 523.25, offset: 0, duration: .14, level: .085 }, /* 오류 항목에 대응하는 값을 지정한다 */
    { frequency: 415.30, offset: .084, duration: .16, level: .079 }], /* frequency를 알림음 처리에 사용한다 */
} satisfies Record<OperationToast['status'], Tone[]> /* 알림음의 처리 단계를 마친다 */

export function playOperationToastSound(audio: BaseAudioContext, status: OperationToast['status']) { /* audio, 상태를 받아 알림음의 playOperationToastSound 작업을 처리한다 */
  const start = audio.currentTime + .008 /* 알림음의 시작을 정한다 */
  const silence = .0001 /* 알림음의 silence를 정한다 */
  for (const { frequency, offset, duration, level } of sounds[status]) { /* 알림음에서 { frequency, offset, duration, level }를 하나씩 처리한다 */
    const oscillator = audio.createOscillator() /* createOscillator 호출 결과를 oscillator 값으로 사용한다 */
    const gain = audio.createGain() /* createGain 호출 결과를 gain 값으로 사용한다 */
    const at = start + offset /* 알림음의 시각을 정한다 */
    oscillator.type = 'sine' /* 알림음의 oscillator.type를 정한다 */
    oscillator.frequency.setValueAtTime(frequency, at) /* 알림음에서 setValueAtTime를 호출한다 */
    gain.gain.setValueAtTime(silence, at) /* 알림음에서 setValueAtTime를 호출한다 */
    gain.gain.linearRampToValueAtTime(level, at + .018) /* 알림음에서 linearRampToValueAtTime를 호출한다 */
    gain.gain.exponentialRampToValueAtTime(silence, at + duration) /* 알림음에서 exponentialRampToValueAtTime를 호출한다 */
    oscillator.connect(gain).connect(audio.destination) /* 알림음에서 connect을 호출한다 */
    oscillator.onended = () => { oscillator.disconnect(); gain.disconnect() } /* 알림음에서 사용할 oscillator.onended 함수를 정의한다 */
    oscillator.start(at) /* 알림음에서 start을 호출한다 */
    oscillator.stop(at + duration) /* 알림음에서 stop을 호출한다 */
  } /* playOperationToastSound의 처리 범위를 닫는다 */
} /* playOperationToastSound의 처리 범위를 닫는다 */
