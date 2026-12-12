import { managementFetch } from '../../api/client.ts'
export type Session = { username: string }

export class AuthError extends Error {
  constructor(public status: number) {
    super('Account request failed')
  }
}

async function authRequest(path: string, options?: RequestInit) {
  const response = await managementFetch(`/api/auth/${path}`, options)
  if (!response.ok) throw new AuthError(response.status)
  return response
}

export async function getSession(signal?: AbortSignal): Promise<Session | null> {
  try {
    const response = await authRequest('session', { signal })
    const result: unknown = await response.json()
    if (!result || typeof result !== 'object' || !('username' in result) || typeof result.username !== 'string' || !result.username) {
      throw new Error('Invalid session response')
    }
    return { username: result.username }
  } catch (error) {
    if (error instanceof AuthError && error.status === 401) return null
    throw error
  }
}

async function submitAuth(path: string, body?: Record<string, string>) {
  await authRequest(path, {
    method: 'POST',
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
}

export function signIn(username: string, password: string) {
  return submitAuth('login', { username, password })
}

export function signOut() {
  return submitAuth('logout')
}

export function changePassword(currentPassword: string, newPassword: string) {
  return submitAuth('password', { current_password: currentPassword, new_password: newPassword })
}

export async function passwordRecoveryEnabled(signal: AbortSignal) {
  const response = await authRequest('password/recovery', { signal })
  const result: { enabled?: boolean } | null = await response.json()
  return result?.enabled === true
}

export async function resetPassword(newPassword: string) {
  const response = await authRequest('password/reset', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ new_password: newPassword }),
  })
  if (response.status !== 204) throw new AuthError(response.status)
}
