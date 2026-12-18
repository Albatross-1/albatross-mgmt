import { ChevronRight, FileCode2, Folder, FolderOpen } from 'lucide-react'
import { useEffect, useId, useMemo, useRef } from 'react'
import { directoryTree, sourceExtensions } from './terraformSourceFiles'
import type { SourceDirectory, TerraformFileDraft, TerraformSourceFile } from './terraformSourceFiles'

type TreeProps = {
  directory: SourceDirectory; prefix: string; selectedPath?: string
  draft: Record<string, string>; onSelect: (path: string) => void; disabled: boolean
}

function SourceFileTree({ directory, prefix, selectedPath, draft, onSelect, disabled }: TreeProps) {
  return <ul className="console-source-tree">
    {[...directory.directories].map(([name, child]) => {
      const path = prefix + name
      return <li key={path}>
        <details>
          <summary title={path} data-path={path} aria-current={selectedPath === path || undefined}>
            <ChevronRight size={12} className="console-source-folder-chevron" aria-hidden="true" />
            <Folder size={14} aria-hidden="true" /><bdi>{name}</bdi>
          </summary>
          {child.directories.size || child.files.length
            ? <SourceFileTree directory={child} prefix={path + '/'} selectedPath={selectedPath}
                draft={draft} onSelect={onSelect} disabled={disabled} />
            : <span className="console-source-empty subtle">표시할 파일 없음</span>}
        </details>
      </li>
    })}
    {directory.files.map(({ name, path }) => <li key={path}>
      <button type="button" aria-pressed={selectedPath === path} data-path={path} title={path}
        disabled={disabled} onClick={() => onSelect(path)}>
        <FileCode2 size={14} aria-hidden="true" /><bdi>{name}</bdi>
        {Object.hasOwn(draft, path) && <span className="visually-hidden"> (편집됨)</span>}
      </button>
    </li>)}
  </ul>
}

export function TerraformSourceWorkspace({ files, directories, selectedPath, selected, draft, onSelect, onEdit, newFile, onNewFileChange, saving, writable }: {
  files: TerraformSourceFile[]; directories: string[]; selectedPath?: string
  selected?: TerraformSourceFile; draft: Record<string, string>
  onSelect: (path: string) => void; onEdit: (file: TerraformSourceFile, content: string) => void
  newFile?: TerraformFileDraft; onNewFileChange: (file: TerraformFileDraft) => void; saving: boolean; writable: boolean
}) {
  const editorId = useId()
  const pathId = useId()
  const list = useRef<HTMLDivElement>(null)
  const tree = useMemo(() => directoryTree(files, directories), [files, directories])
  const editable = writable && selected?.editable === true
  const folder = newFile?.kind === 'directory'
  const highlight = newFile ? newFile.parent : selectedPath

  useEffect(() => {
    // 생성한 경로까지 펼치되 다른 가지의 열림 상태는 유지한다.
    if (!highlight || !list.current) return
    const current = [...list.current.querySelectorAll<HTMLElement>('[data-path]')].find(node => node.dataset.path === highlight)
    if (!current) return
    let parent = current.closest('details')
    while (parent) {
      parent.open = true
      parent = parent.parentElement?.closest('details') ?? null
    }
    current.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [highlight, tree])

  return <div className="console-source-workspace">
    <div ref={list} className="console-source-files" role="group" aria-label="Terraform 파일 목록">
      {files.length || directories.length ? <SourceFileTree directory={tree} prefix="" selectedPath={highlight}
        draft={draft} onSelect={onSelect} disabled={saving || Boolean(newFile)} />
        : <p className="subtle">표시할 파일 없음</p>}
    </div>
    <div className="console-source-editor">
      {newFile ? <>
        <div className="console-source-location">
          <label>상위 폴더
            <select className="console-source-path" value={newFile.parent} disabled={saving}
              onChange={event => onNewFileChange({ ...newFile, parent: event.currentTarget.value })}>
              <option value="">최상위 폴더</option>
              {directories.map(path => <option key={path} value={path}>{path}</option>)}
            </select>
          </label>
          <label htmlFor={pathId}>{folder ? '폴더 이름' : '파일 이름'}
            <input autoFocus id={pathId} className="console-source-path mono" placeholder={folder ? '예: modules' : '예: main.tf'}
              value={newFile.path} aria-describedby={pathId + '-hint'} disabled={saving}
              spellCheck={false} autoCapitalize="off" autoComplete="off"
              onChange={event => onNewFileChange({ ...newFile, path: event.currentTarget.value })} />
          </label>
        </div>
        <div className="console-source-hint">
          <p id={pathId + '-hint'} className="subtle">영문, 숫자, 점, 밑줄, 하이픈을 쓸 수 있습니다.</p>
          {!folder && <details>
            <summary>지원 형식</summary>
            <p className="mono">{['tf.json', ...sourceExtensions].map(ext => '.' + ext).join(' ')}</p>
          </details>}
        </div>
        {!folder && <>
          <label htmlFor={editorId}>새 파일 내용</label>
          <textarea id={editorId} dir="ltr" wrap="off" spellCheck={false} autoCapitalize="off" autoComplete="off"
            readOnly={saving} value={newFile.content} onChange={event => onNewFileChange({ ...newFile, content: event.currentTarget.value })} />
        </>}
      </> : selected ? <>
        <div className="console-source-editor-heading">
          <label htmlFor={editorId}><bdi className="mono">{selected.path}</bdi></label>
          {!editable && <span className="subtle">읽기 전용</span>}
        </div>
        <textarea key={selected.path} id={editorId} dir="ltr" wrap="off" spellCheck={false} autoCapitalize="off" autoComplete="off"
          readOnly={saving || !editable} value={draft[selected.path] ?? selected.content}
          onChange={event => onEdit(selected, event.currentTarget.value)} />
      </> : <div className="console-source-folder-info">
        {selectedPath && <><FolderOpen size={24} aria-hidden="true" /><bdi className="mono">{selectedPath}</bdi></>}
        <p className="subtle">{writable ? '이 폴더에 파일이나 하위 폴더를 추가하세요.' : '표시할 파일이 없습니다.'}</p>
      </div>}
    </div>
  </div>
}
