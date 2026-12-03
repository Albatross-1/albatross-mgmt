export type TerraformSourceFile = { path: string; content: string; editable: boolean }
export type TerraformFileDraft = Pick<TerraformSourceFile, 'path' | 'content'>

export function validTerraformSourcePath(path: string) {
  const parts = path.split('/')
  const filename = parts.pop()
  return Boolean(path === path.trim() && filename && /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}\.tf(?:\.json)?$/.test(filename)
    && parts.length <= 12 && parts.every((part) => /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}$/.test(part)))
}
