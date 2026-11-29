import { FileCode2 } from 'lucide-react'
import { useId } from 'react'

export type TerraformSourceFile = { path: string; content: string }

export function TerraformSourceWorkspace({ files, selected, draft, onSelect, onEdit }: {
  files: TerraformSourceFile[]; selected?: TerraformSourceFile; draft: Record<string, string>
  onSelect: (path: string) => void; onEdit: (file: TerraformSourceFile, content: string) => void
}) {
  const editorId = useId()
  if (!selected) return <p>편집할 Terraform 파일이 없습니다.</p>

  return <div className="console-source-workspace">
    <div className="console-source-files" role="group" aria-label="Terraform 파일 목록">
      {files.map(({ path }) => <button key={path} type="button" dir="ltr" aria-pressed={selected.path === path}
        onClick={() => onSelect(path)}>
        <FileCode2 size={14} aria-hidden="true" /> {path}
        {Object.hasOwn(draft, path) && <span className="visually-hidden"> (편집됨)</span>}
      </button>)}
    </div>
    <div className="console-source-editor">
      <label htmlFor={editorId}><bdi className="mono">{selected.path}</bdi></label>
      <textarea key={selected.path} id={editorId} dir="ltr" wrap="off" spellCheck={false} autoCapitalize="off" autoComplete="off"
        value={draft[selected.path] ?? selected.content} onChange={(event) => onEdit(selected, event.currentTarget.value)} />
    </div>
  </div>
}
