import { LoaderCircle } from 'lucide-react'
import { useId } from 'react'
import type { ReactNode, RefObject } from 'react'
import { Dialog } from '../../components/Dialog'
import { StatusMark } from '../../components/visuals'
import type { Tone } from '../../components/visuals'

export function FixStatus({ label, tone, spinning = false }: { label: string; tone: Tone; spinning?: boolean }) {
  return <div className={`fix-status ${tone}`} role="status">
    <StatusMark tone={tone} icon={spinning ? LoaderCircle : undefined} /><strong>{label}</strong>
  </div>
}

export function FixConsent({ accepted, onChange }: { accepted: boolean; onChange: (accepted: boolean) => void }) {
  return <label className="fix-consent">
    <input type="checkbox" checked={accepted} onChange={(event) => onChange(event.target.checked)} />
    <span>조치 영향을 확인하고 동의합니다.</span>
  </label>
}

export function FixOperationDialog({ dialog, title, nodeName, children, footer, awaitingDecision, onClose }: {
  dialog: RefObject<HTMLDialogElement | null>
  title: string
  nodeName: string
  children: ReactNode
  footer?: ReactNode
  awaitingDecision: boolean
  onClose: () => void
}) {
  const titleId = useId()
  return <Dialog ref={dialog} className="fix-dialog" aria-labelledby={titleId} onClose={onClose}>
    <header className="fix-dialog-head">
      <h2 id={titleId}>{title}</h2><p>{nodeName}</p>
    </header>
    <div className="fix-dialog-body">{children}</div>
    <footer className="button-group fix-dialog-actions">
      <button type="button" className="btn btn-outline ops-button" autoFocus onClick={() => dialog.current?.close()}>
        {awaitingDecision ? '취소' : '닫기'}
      </button>
      {footer}
    </footer>
  </Dialog>
}
