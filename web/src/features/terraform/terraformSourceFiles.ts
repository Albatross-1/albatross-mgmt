export type TerraformSourceFile = { path: string; content: string; editable: boolean } /* 구성 파일에서 사용할 TerraformSourceFile 타입을 정의한다 */
export type TerraformFileDraft = Pick<TerraformSourceFile, 'path' | 'content'> /* 구성 파일에서 사용할 TerraformFileDraft 타입을 정의한다 */

export function validTerraformSourcePath(path: string) { /* 경로를 받아 구성 파일의 validTerraformSourcePath 작업을 처리한다 */
  const parts = path.split('/') /* split 호출 결과를 parts 값으로 사용한다 */
  const filename = parts.pop() /* pop 호출 결과를 filename 값으로 사용한다 */
  return Boolean(path === path.trim() && filename && /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}\.tf(?:\.json)?$/.test(filename) /* Boolean 호출 결과를 반환한다 */
    && parts.length <= 12 && parts.every((part) => /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}$/.test(part))) /* parts.length 조건도 함께 만족해야 한다 */
} /* validTerraformSourcePath의 처리 범위를 닫는다 */
