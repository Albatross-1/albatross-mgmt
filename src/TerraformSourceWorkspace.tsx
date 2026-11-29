import { ChevronRight, FileCode2, Folder } from 'lucide-react'
import { useId, useMemo } from 'react'

export type TerraformSourceFile = { path: string; content: string; editable?: boolean }

type SourceDirectory = {
  directories: Map<string, SourceDirectory>
  files: { name: string; path: string }[]
}

export function isEditableTerraformSource(file: TerraformSourceFile) {
  return !file.path.includes('/') && file.editable !== false
}

function sourceDirectory(): SourceDirectory {
  return { directories: new Map(), files: [] }
}

function directoryTree(files: TerraformSourceFile[]) {
  const root = sourceDirectory()
  for (const { path } of files) {
    const parts = path.split('/')
    const name = parts.pop()!
    let directory = root
    for (const part of parts) {
      let child = directory.directories.get(part)
      if (!child) {
        child = sourceDirectory()
        directory.directories.set(part, child)
      }
      directory = child
    }
    directory.files.push({ name, path })
  }
  return root
}

function SourceFileTree({ directory, selectedPath, draft, onSelect }: {
  directory: SourceDirectory; selectedPath: string; draft: Record<string, string>; onSelect: (path: string) => void
}) {
  return <ul className="console-source-tree">
    {[...directory.directories].map(([name, child]) => <li key={name}>
      <details open>
        <summary title={name}>
          <ChevronRight size={12} className="console-source-folder-chevron" aria-hidden="true" />
          <Folder size={14} aria-hidden="true" /><bdi>{name}</bdi>
        </summary>
        <SourceFileTree directory={child} selectedPath={selectedPath} draft={draft} onSelect={onSelect} />
      </details>
    </li>)}
    {directory.files.map(({ name, path }) => <li key={path}>
      <button type="button" aria-pressed={selectedPath === path} title={path} onClick={() => onSelect(path)}>
        <FileCode2 size={14} aria-hidden="true" /><bdi>{name}</bdi>
        {Object.hasOwn(draft, path) && <span className="visually-hidden"> (편집됨)</span>}
      </button>
    </li>)}
  </ul>
}

export function TerraformSourceWorkspace({ files, selected, draft, onSelect, onEdit }: {
  files: TerraformSourceFile[]; selected?: TerraformSourceFile; draft: Record<string, string>
  onSelect: (path: string) => void; onEdit: (file: TerraformSourceFile, content: string) => void
}) {
  const editorId = useId()
  const tree = useMemo(() => directoryTree(files), [files])
  if (!selected) return <p>편집할 Terraform 파일이 없습니다.</p>
  const editable = isEditableTerraformSource(selected)

  return <div className="console-source-workspace">
    <div className="console-source-files" role="group" aria-label="Terraform 파일 목록">
      <SourceFileTree directory={tree} selectedPath={selected.path} draft={draft} onSelect={onSelect} />
    </div>
    <div className="console-source-editor">
      <div className="console-source-editor-heading">
        <label htmlFor={editorId}><bdi className="mono">{selected.path}</bdi></label>
        {!editable && <span className="subtle">읽기 전용</span>}
      </div>
      <textarea key={selected.path} id={editorId} dir="ltr" wrap="off" spellCheck={false} autoCapitalize="off" autoComplete="off"
        readOnly={!editable} value={draft[selected.path] ?? selected.content}
        onChange={(event) => onEdit(selected, event.currentTarget.value)} />
    </div>
  </div>
}
