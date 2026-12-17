import { ChevronRight, FileCode2, Folder } from 'lucide-react' /* Terraform 편집기에 쓸 아이콘을 선택한다 */
import { useId, useMemo } from 'react' /* Terraform 편집기에 필요한 React 기능을 불러온다 */
import type { TerraformFileDraft, TerraformSourceFile } from './terraformSourceFiles' /* terraformSourceFiles에서 타입 정보만 가져온다 */

type SourceDirectory = { /* Terraform 편집기에서 사용할 SourceDirectory 타입을 정의한다 */
  directories: Map<string, SourceDirectory> /* directories 항목에 대응하는 값을 지정한다 */
  files: { name: string; path: string }[] /* 파일 목록 항목에 대응하는 값을 지정한다 */
} /* SourceDirectory의 처리 범위를 닫는다 */

function sourceDirectory(): SourceDirectory { /* Terraform 편집기에서 sourceDirectory 작업을 처리한다 */
  return { directories: new Map(), files: [] } /* Terraform 편집기 처리 결과를 호출부에 반환한다 */
} /* sourceDirectory의 처리 범위를 닫는다 */

function directoryTree(files: TerraformSourceFile[]) { /* 파일 목록을 받아 Terraform 편집기의 directoryTree 작업을 처리한다 */
  const root = sourceDirectory() /* sourceDirectory 호출 결과를 루트 값으로 사용한다 */
  for (const { path } of files) { /* Terraform 편집기에서 { path }를 하나씩 처리한다 */
    const parts = path.split('/') /* split 호출 결과를 parts 값으로 사용한다 */
    const name = parts.pop()! /* pop 호출 결과를 이름 값으로 사용한다 */
    let directory = root /* Terraform 편집기의 디렉터리를 정한다 */
    for (const part of parts) { /* Terraform 편집기에서 part을 하나씩 처리한다 */
      let child = directory.directories.get(part) /* get 호출 결과를 child 값으로 사용한다 */
      if (!child) { /* child 조건이 성립하지 않는 경우를 처리한다 */
        child = sourceDirectory() /* sourceDirectory 호출 결과를 child 값으로 사용한다 */
        directory.directories.set(part, child) /* directory.directories을 저장한다 */
      } /* directoryTree의 처리 범위를 닫는다 */
      directory = child /* Terraform 편집기의 디렉터리를 정한다 */
    } /* directoryTree의 처리 범위를 닫는다 */
    directory.files.push({ name, path }) /* directory.files에 항목을 추가한다 */
  } /* directoryTree의 처리 범위를 닫는다 */
  return root /* 루트를 호출부에 반환한다 */
} /* directoryTree의 처리 범위를 닫는다 */

function SourceFileTree({ directory, selectedPath, draft, onSelect, disabled }: { /* Terraform 편집기의 SourceFileTree를 화면에 구성한다 */
  directory: SourceDirectory; selectedPath?: string; draft: Record<string, string>; onSelect: (path: string) => void; disabled: boolean /* 디렉터리 항목에 대응하는 값을 지정한다 */
}) { /* SourceFileTree의 처리 단계를 마친다 */
  return <ul className="console-source-tree">{/* Terraform 편집기 목록을 배치한다 */}
    {[...directory.directories].map(([name, child]) => <li key={name}>{/* Terraform 편집기에서 사용할 콜백의 입력과 동작을 지정한다 */}
      <details open>{/* Terraform 편집기 상세 영역을 배치한다 */}
        <summary title={name}>{/* Terraform 편집기 펼침 제목을 배치한다 */}
          <ChevronRight size={12} className="console-source-folder-chevron" aria-hidden="true" />{/* Terraform 편집기의 장식 요소를 화면 읽기 순서에서 뺀다 */}
          <Folder size={14} aria-hidden="true" /><bdi>{name}</bdi>{/* Terraform 편집기의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        </summary>{/* Terraform 편집기 펼침 제목을 닫는다 */}
        <SourceFileTree directory={child} selectedPath={selectedPath} draft={draft} onSelect={onSelect} disabled={disabled} />{/* Terraform 편집기에서 SourceFileTree를 렌더링한다 */}
      </details>{/* Terraform 편집기 상세 영역을 닫는다 */}
    </li>)}{/* Terraform 편집기 목록 항목을 닫는다 */}
    {directory.files.map(({ name, path }) => <li key={path}>{/* directory.files을 순서대로 화면에 표시한다 */}
      <button type="button" aria-pressed={selectedPath === path} title={path} disabled={disabled} onClick={() => onSelect(path)}>{/* Terraform 편집기 작업 버튼을 화면에 배치한다 */}
        <FileCode2 size={14} aria-hidden="true" /><bdi>{name}</bdi>{/* Terraform 편집기의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        {Object.hasOwn(draft, path) && <span className="visually-hidden"> (편집됨)</span>}{/* 표시 조건에 맞는 Terraform 편집기 내용만 렌더링한다 */}
      </button>{/* Terraform 편집기 버튼을 닫는다 */}
    </li>)}{/* Terraform 편집기 목록 항목을 닫는다 */}
  </ul> /* Terraform 편집기 목록을 닫는다 */
} /* SourceFileTree의 처리 범위를 닫는다 */

export function TerraformSourceWorkspace({ files, selected, draft, onSelect, onEdit, newFile, onNewFileChange, saving, writable }: { /* Terraform 편집기의 TerraformSourceWorkspace를 화면에 구성한다 */
  files: TerraformSourceFile[]; selected?: TerraformSourceFile; draft: Record<string, string> /* 파일 목록 항목에 대응하는 값을 지정한다 */
  onSelect: (path: string) => void; onEdit: (file: TerraformSourceFile, content: string) => void /* onSelect 호출에 필요한 인수를 정한다 */
  newFile?: TerraformFileDraft; onNewFileChange: (file: TerraformFileDraft) => void; saving: boolean; writable: boolean /* 신규 파일 항목에 대응하는 값을 지정한다 */
}) { /* TerraformSourceWorkspace의 처리 단계를 마친다 */
  const editorId = useId() /* Terraform 편집기에서 editorId를 관리할 훅을 호출한다 */
  const pathId = useId() /* Terraform 편집기에서 경로 ID를 관리할 훅을 호출한다 */
  const tree = useMemo(() => directoryTree(files), [files]) /* tree 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
  const editable = writable && selected?.editable === true /* editable 값을 결정할 조건을 비교한다 */

  return <div className="console-source-workspace">{/* Terraform 편집기 영역을 배치한다 */}
    <div className="console-source-files" role="group" aria-label="Terraform 파일 목록">{/* Terraform 편집기 영역을 배치한다 */}
      {files.length ? <SourceFileTree directory={tree} selectedPath={newFile ? undefined : selected?.path} /* 표시 조건에 맞는 Terraform 편집기 내용만 렌더링한다 */
        draft={draft} onSelect={onSelect} disabled={saving || Boolean(newFile)} /> /* draft을 하위 컴포넌트에 전달한다 */
        : <p className="subtle">Terraform 파일 없음</p>}{/* Terraform 편집기 조건이 거짓일 때 사용할 값을 정한다 */}
    </div>{/* Terraform 편집기 영역을 닫는다 */}
    <div className="console-source-editor">{/* Terraform 편집기 영역을 배치한다 */}
      {newFile ? <>{/* 표시 조건에 맞는 Terraform 편집기 내용만 렌더링한다 */}
        <label htmlFor={pathId}>구성 폴더 기준 파일 경로</label>{/* ‘구성 폴더 기준 파일 경로’ 입력 안내를 표시한다 */}
        <input id={pathId} className="console-source-path mono" placeholder="network.tf" value={newFile.path} /* Terraform 편집기 입력란을 배치한다 */
          aria-describedby={pathId + '-hint'} disabled={saving} /* Terraform 편집기에서 접근성 상태를 보조 기기에 전달한다 */
          spellCheck={false} autoCapitalize="off" autoComplete="off" /* spellCheck을 하위 컴포넌트에 전달한다 */
          onChange={(event) => onNewFileChange({ ...newFile, path: event.currentTarget.value })} />{/* Terraform 편집기에서 입력값이 바뀔 때 상태를 갱신한다 */}
        <p id={pathId + '-hint'} className="subtle">하위 경로에는 기존 폴더를 사용하세요.</p>{/* ‘하위 경로에는 기존 폴더를 사용하세요.’ 문단을 표시한다 */}
        <label htmlFor={editorId}>새 파일 내용</label>{/* ‘새 파일 내용’ 입력 안내를 표시한다 */}
        <textarea id={editorId} dir="ltr" wrap="off" spellCheck={false} autoCapitalize="off" autoComplete="off" /* Terraform 편집기 여러 줄 입력란을 배치한다 */
          readOnly={saving} value={newFile.content} onChange={(event) => onNewFileChange({ ...newFile, content: event.currentTarget.value })} />{/* readOnly를 하위 컴포넌트에 전달한다 */}
      </> : selected ? <>{/* Terraform 편집기에서 여러 요소를 추가 태그 없이 묶는다 */}
        <div className="console-source-editor-heading">{/* Terraform 편집기 영역을 배치한다 */}
          <label htmlFor={editorId}><bdi className="mono">{selected.path}</bdi></label>{/* Terraform 편집기 입력 안내를 배치한다 */}
          {!editable && <span className="subtle">읽기 전용</span>}{/* 표시 조건에 맞는 Terraform 편집기 내용만 렌더링한다 */}
        </div>{/* Terraform 편집기 영역을 닫는다 */}
        <textarea key={selected.path} id={editorId} dir="ltr" wrap="off" spellCheck={false} autoCapitalize="off" autoComplete="off" /* Terraform 편집기 여러 줄 입력란을 배치한다 */
          readOnly={saving || !editable} value={draft[selected.path] ?? selected.content} /* readOnly를 하위 컴포넌트에 전달한다 */
          onChange={(event) => onEdit(selected, event.currentTarget.value)} />{/* Terraform 편집기에서 입력값이 바뀔 때 상태를 갱신한다 */}
      </> : <p className="subtle">파일을 선택하거나 추가하세요.</p>}{/* Terraform 편집기에서 여러 요소를 추가 태그 없이 묶는다 */}
    </div>{/* Terraform 편집기 영역을 닫는다 */}
  </div> /* Terraform 편집기 영역을 닫는다 */
} /* TerraformSourceWorkspace의 처리 범위를 닫는다 */
