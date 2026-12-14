import { FixConsent } from './FixOperationDialog'
import { ConfirmDialog } from '../../components/Dialog'
import { useId, useRef, useState } from 'react'
import type { ReactNode } from 'react'

export function FixConfirm({ title, trigger, children, consent, disabled, onConfirm }: {
  title: string
  trigger: ReactNode
  children: ReactNode
  consent?: boolean
  disabled?: boolean
  onConfirm: (consent: boolean) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const [accepted, setAccepted] = useState(false)
  return <>
    <button type="button" className="btn btn-solid ops-button" disabled={disabled} onClick={() => {
      setAccepted(false)
      dialog.current?.showModal()
    }}>{trigger}</button>
    <ConfirmDialog dialog={dialog} titleId={titleId} title={title} confirmLabel="확인"
      className="fix-dialog" disabled={disabled || (consent && !accepted)} onConfirm={() => {
        if (disabled || (consent && !accepted)) return
        dialog.current?.close()
        onConfirm(accepted)
      }}>
      {children}
      {consent && <FixConsent accepted={accepted} onChange={setAccepted} />}
    </ConfirmDialog>
  </>
}
