export class TerraformRequestError extends Error {
  constructor(readonly status: number, readonly code: string | undefined, message: string) { super(message) }
}

export async function readTerraform<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { cache: 'no-store', ...init })
  const payload = await response.json().catch(() => null)
  if (!response.ok) throw new TerraformRequestError(response.status, payload?.detail?.code,
    payload?.detail?.message ?? 'Terraform 요청을 처리하지 못했습니다.')
  if (!payload) throw new Error('Terraform 응답을 확인할 수 없습니다.')
  return payload as T
}

export function postTerraform<T>(path: string, input: object, signal?: AbortSignal) {
  return readTerraform<T>(path, {
    method: 'POST', signal,
    headers: { 'Content-Type': 'application/json', 'X-Albatross-Terraform': '1' },
    body: JSON.stringify(input),
  })
}
