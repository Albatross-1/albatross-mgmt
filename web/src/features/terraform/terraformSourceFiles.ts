export type TerraformSourceFile = { path: string; content: string; editable: boolean }
export type TerraformFileDraft = Pick<TerraformSourceFile, 'path' | 'content'> & {
  kind: 'directory' | 'file'
  parent: string
}

// 웹에서는 입력 중에만 안내하고 API가 경로, 내용, 링크를 다시 확인한다.
const privateSuffix = /\.(?:multipass|jks|keystore|kdbx|gpg|asc|ovpn|p8|der|csr|crt|cer|ppk|pub|dump|db|sqlite3?|sql|bak|backup|old|orig|sw[op]|log|zip|tar|tgz|gz|xz|bz2|7z|rar)$/i
const hiddenEntries = new Set(['albatross-stack.json', 'pyvenv.cfg', '__pycache__', 'node_modules'])
const protectedName = /(?:^|[._-])(?:tfvars|tfstate|tfplan|state|plan|env|dotenv|vault|sops|secrets?|credentials?|passwords?|passwd|tokens?|auth|private|keys?|api[_-]?key|access[_-]?key|service[_-]?account|certs?|ssh|pki|pem|p12|pfx|kubeconfig|id_(?:rsa|dsa|ecdsa|ed25519)|inventory|backend[_-]?config|locks?|crash|backup[_-]?state)(?:[._-]|$)/i

export function validTerraformSourcePath(path: string, kind: TerraformFileDraft['kind'] = 'file') {
  const parts = path.split('/')
  if (path.length > 1024 || path !== path.trim() || parts.length > (kind === 'directory' ? 12 : 13)) return false
  if (!parts.every(part => /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}$/.test(part) && !part.endsWith('.')
    && !protectedName.test(part) && !part.toLowerCase().includes('.tfstate') && !hiddenEntries.has(part.toLowerCase()))) return false
  return kind === 'directory' || !privateSuffix.test(path)
}

// 최상위 이름은 하위 경로 규칙과 구성 ID 규칙을 모두 만족해야 한다.
export function rootFolderError(name: string, choices: ReadonlyArray<{ id: string }>) {
  if (!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(name) || name.endsWith('.') || name.trim() !== name)
    return '영문이나 숫자로 시작하고 영문, 숫자, 점, 밑줄, 하이픈을 써서 64자 이내로 입력하세요. 끝에 점은 쓸 수 없습니다.'
  if (['default', 'worktree', 'persistent'].includes(name.toLowerCase()) || !validTerraformSourcePath(name, 'directory'))
    return '예약된 이름이나 민감한 이름은 쓸 수 없습니다. 다른 폴더 이름을 입력하세요.'
  return choices.some(option => option.id === name) ? '같은 이름의 폴더가 있습니다.' : ''
}

export function parentPath(path: string) {
  return path.slice(0, Math.max(0, path.lastIndexOf('/')))
}

export function newEntryError(path: string, kind: TerraformFileDraft['kind'], directories: string[], files: TerraformSourceFile[]) {
  if (!validTerraformSourcePath(path, kind)) return '이름과 확장자를 확인하세요. 숨김 경로와 민감한 파일은 추가할 수 없습니다.'
  if (directories.includes(path) || files.some(file => file.path === path)) return '같은 이름의 폴더나 파일이 있습니다.'
  const parent = parentPath(path)
  return parent && !directories.includes(parent) ? '상위 폴더를 먼저 추가하세요.' : ''
}

export type SourceDirectory = {
  directories: Map<string, SourceDirectory>
  files: { name: string; path: string }[]
}

export function directoryTree(files: TerraformSourceFile[], directories: string[]) {
  const root: SourceDirectory = { directories: new Map(), files: [] }
  function ensureDirectory(parts: string[]) {
    let node = root
    for (const part of parts) {
      let child = node.directories.get(part)
      if (!child) {
        child = { directories: new Map(), files: [] }
        node.directories.set(part, child)
      }
      node = child
    }
    return node
  }
  // 빈 폴더와 이전 API가 파일 경로로만 알려 준 폴더를 같은 트리에 합친다.
  for (const path of directories) ensureDirectory(path.split('/'))
  for (const { path } of files) {
    const parts = path.split('/')
    const name = parts.pop()!
    ensureDirectory(parts).files.push({ name, path })
  }
  return root
}
