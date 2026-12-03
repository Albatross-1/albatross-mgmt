import { ChevronRight, FileCode2, Folder } from 'lucide-react'
import { useId, useMemo } from 'react'
import type { TerraformFileDraft, TerraformSourceFile } from './terraformSourceFiles'

type SourceDirectory = {
  directories: Map<string, SourceDirectory>
  files: { name: string; path: string }[]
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

function SourceFileTree({ directory, selectedPath, draft, onSelect, disabled }: {
  directory: SourceDirectory; selectedPath?: string; draft: Record<string, string>; onSelect: (path: string) => void; disabled: boolean
}) {
  return <ul className="console-source-tree">
    {[...directory.directories].map(([name, child]) => <li key={name}>
      <details open>
        <summary title={name}>
          <ChevronRight size={12} className="console-source-folder-chevron" aria-hidden="true" />
          <Folder size={14} aria-hidden="true" /><bdi>{name}</bdi>
        </summary>
        <SourceFileTree directory={child} selectedPath={selectedPath} draft={draft} onSelect={onSelect} disabled={disabled} />
      </details>
    </li>)}
    {directory.files.map(({ name, path }) => <li key={path}>
      <button type="button" aria-pressed={selectedPath === path} title={path} disabled={disabled} onClick={() => onSelect(path)}>
        <FileCode2 size={14} aria-hidden="true" /><bdi>{name}</bdi>
        {Object.hasOwn(draft, path) && <span className="visually-hidden"> (편집됨)</span>}
      </button>
    </li>)}
  </ul>
}

export function TerraformSourceWorkspace({ files, selected, draft, onSelect, onEdit, newFile, onNewFileChange, saving, writable }: {
  files: TerraformSourceFile[]; selected?: TerraformSourceFile; draft: Record<string, string>
  onSelect: (path: string) => void; onEdit: (file: TerraformSourceFile, content: string) => void
  newFile?: TerraformFileDraft; onNewFileChange: (file: TerraformFileDraft) => void; saving: boolean; writable: boolean
}) {
  const editorId = useId()
  const pathId = useId()
  const tree = useMemo(() => directoryTree(files), [files])
  const editable = writable && selected?.editable === true

  return <div className="console-source-workspace">
    <div className="console-source-files" role="group" aria-label="Terraform 파일 목록">
      {files.length ? <SourceFileTree directory={tree} selectedPath={newFile ? undefined : selected?.path}
        draft={draft} onSelect={onSelect} disabled={saving || Boolean(newFile)} />
        : <p className="subtle">Terraform 파일 없음</p>}
    </div>
    <div className="console-source-editor">
      {newFile ? <>
        <label htmlFor={pathId}>구성 폴더 기준 파일 경로</label>
        <input id={pathId} className="console-source-path mono" placeholder="network.tf" value={newFile.path}
          aria-describedby={pathId + '-hint'} disabled={saving}
          spellCheck={false} autoCapitalize="off" autoComplete="off"
          onChange={(event) => onNewFileChange({ ...newFile, path: event.currentTarget.value })} />
        <p id={pathId + '-hint'} className="subtle">하위 경로에는 기존 폴더를 사용하세요.</p>
        <label htmlFor={editorId}>새 파일 내용</label>
        <textarea id={editorId} dir="ltr" wrap="off" spellCheck={false} autoCapitalize="off" autoComplete="off"
          readOnly={saving} value={newFile.content} onChange={(event) => onNewFileChange({ ...newFile, content: event.currentTarget.value })} />
      </> : selected ? <>
        <div className="console-source-editor-heading">
          <label htmlFor={editorId}><bdi className="mono">{selected.path}</bdi></label>
          {!editable && <span className="subtle">읽기 전용</span>}
        </div>
        <textarea key={selected.path} id={editorId} dir="ltr" wrap="off" spellCheck={false} autoCapitalize="off" autoComplete="off"
          readOnly={saving || !editable} value={draft[selected.path] ?? selected.content}
          onChange={(event) => onEdit(selected, event.currentTarget.value)} />
      </> : <p className="subtle">파일을 선택하거나 추가하세요.</p>}
    </div>
  </div>
}
