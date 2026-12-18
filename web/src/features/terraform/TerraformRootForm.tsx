import { FolderPlus } from 'lucide-react'
import { useId, useState } from 'react'
import { rootFolderError } from './terraformSourceFiles'
import type { TerraformConfigurations } from './terraformPlanState'

type Props = {
  choices: TerraformConfigurations['configurations']
  saving: boolean
  onCancel: () => void
  onCreate: (name: string) => Promise<string>
}

// 구성 폴더와 그 안의 하위 폴더가 섞이지 않도록 생성 위치를 먼저 보여 준다.
export function TerraformRootForm({ choices, saving, onCancel, onCreate }: Props) {
  const id = useId()
  const [name, setName] = useState('')
  const [failure, setFailure] = useState('')
  const invalid = name && rootFolderError(name, choices)
  const error = invalid || failure

  return <form className="console-root-form" onSubmit={async event => {
    event.preventDefault()
    if (saving || !name || invalid) return
    setFailure('')
    const message = await onCreate(name)
    if (message) setFailure(message)
  }}>
    <div className="console-root-row">
      <div className="console-plan-configuration">
        <label htmlFor={id}>새 폴더 이름</label>
        <input id={id} value={name} autoFocus placeholder="my-lab" autoComplete="off" spellCheck={false}
          aria-describedby={id + '-hint'} aria-invalid={Boolean(error)} readOnly={saving}
          onChange={event => { setName(event.currentTarget.value); setFailure('') }} />
      </div>
      <div className="inventory-actions">
        <button type="button" className="btn btn-outline ops-button" disabled={saving} onClick={onCancel}>취소</button>
        <button type="submit" className="btn btn-solid ops-button" disabled={saving || !name || Boolean(invalid)}>
          <FolderPlus size={16} aria-hidden="true" />{saving ? '만드는 중' : '만들기'}
        </button>
      </div>
    </div>
    <p id={id + '-hint'} className={error ? 'console-root-error' : 'subtle'} role="status">
      {error || <>최상위 폴더에 <code>main.tf</code>를 만들고 편집기에서 엽니다.</>}
    </p>
  </form>
}
