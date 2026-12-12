import type { ComponentPropsWithRef, ReactNode, RefObject } from 'react'

type DialogProps = ComponentPropsWithRef<'dialog'> & { dismissBlocked?: boolean }

// Keep the native focus trap and restore focus to the opener. Escape belongs to
// the top dialog, including when a drawer is listening for the same key.
export function Dialog({ dismissBlocked, onCancel, onKeyDown, ...props }: DialogProps) {
  return <dialog {...props}
    onKeyDown={(event) => {
      if (event.key === 'Escape') event.stopPropagation()
      onKeyDown?.(event)
    }}
    onCancel={(event) => {
      if (dismissBlocked) event.preventDefault()
      else onCancel?.(event)
    }} />
}

type ConfirmProps = {
  dialog: RefObject<HTMLDialogElement | null>
  titleId: string
  title: string
  children: ReactNode
  confirmLabel: string
  disabled?: boolean
  onConfirm: () => void
  onClose?: () => void
  className?: string
  descriptionId?: string
  danger?: boolean
}

export function ConfirmDialog({ dialog, titleId, title, children, confirmLabel, disabled,
  onConfirm, onClose, className, descriptionId, danger }: ConfirmProps) {
  const Heading = danger ? 'h3' : 'h2'
  return <Dialog ref={dialog} className={className} role={danger ? 'alertdialog' : undefined}
    aria-labelledby={titleId} aria-describedby={descriptionId} onClose={onClose}>
    <Heading id={titleId}>{title}</Heading>
    {children}
    <div className={danger ? 'inventory-actions' : 'button-group'}>
      <button type="button" className="btn btn-outline ops-button" autoFocus onClick={() => dialog.current?.close()}>취소</button>
      <button type="button" className={danger ? 'btn btn-danger ops-button' : 'btn btn-solid ops-button'}
        disabled={disabled} onClick={onConfirm}>{confirmLabel}</button>
    </div>
  </Dialog>
}
