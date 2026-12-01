import { MutationCache, QueryCache, QueryClient, queryOptions } from '@tanstack/react-query'
import type { components } from './schema'

type Schemas = components['schemas']
export type Project = Schemas['Project']
export type Key = Schemas['Key']
export type Connections = Schemas['Connections']
export type System = Schemas['System']
export type Identity = Schemas['Identity']
type Fields = { path: (string | number)[]; message: string }[]

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string, readonly fields: Fields = []) {
    super(message)
  }

  field(name: string) {
    return this.fields.find(({ path }) => path.at(-1) === name)?.message
  }
}

async function request<T>(path: string, options: { method?: string; body?: unknown; signal?: AbortSignal; csrf?: string } = {}): Promise<T> {
  const { method, body, signal, csrf } = options
  let response: Response
  try {
    response = await fetch('/api/admin' + path, {
      method, signal, credentials: 'same-origin', cache: 'no-store',
      headers: {
        Accept: 'application/json',
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
        ...(csrf ? { 'X-CSRF-Token': csrf } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new ApiError(0, 'network', 'Could not reach the API. Check your connection and try again.')
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => null)
    const message = response.status >= 500 ? 'The API is temporarily unavailable. Try again shortly.' : 'The request could not be completed.'
    throw new ApiError(response.status, payload?.error?.code ?? 'request_failed', payload?.error?.message ?? message, payload?.error?.fields)
  }
  return response.status === 204 ? undefined as T : response.json()
}

const projectPath = (id: string) => '/projects/' + encodeURIComponent(id)
const keysPath = (id: string) => projectPath(id) + '/keys'
const keyPath = (id: string, key: string) => keysPath(id) + '/' + encodeURIComponent(key)

export const api = {
  login: (body: Schemas['Login']) => request<Identity>('/auth/login', { method: 'POST', body }),
  logout: (csrf: string) => request<void>('/auth/logout', { method: 'POST', csrf }),
  createProject: (body: Schemas['ProjectInput'], csrf: string) => request<Project>('/projects', { method: 'POST', body, csrf }),
  changeProject: (id: string, body: Schemas['ProjectPatch'], csrf: string) =>
    request<Project>(projectPath(id), { method: 'PATCH', body, csrf }),
  createKey: (id: string, body: Schemas['KeyInput'], csrf: string) =>
    request<Schemas['NewKey']>(keysPath(id), { method: 'POST', body, csrf }),
  renameKey: (id: string, key: string, body: Schemas['KeyInput'], csrf: string) =>
    request<Key>(keyPath(id, key), { method: 'PATCH', body, csrf }),
  revokeKey: (id: string, key: string, csrf: string) => request<void>(keyPath(id, key), { method: 'DELETE', csrf }),
}

const meKey = ['identity'] as const
export const queries = {
  me: queryOptions({
    queryKey: meKey,
    queryFn: async ({ signal }) => {
      try { return await request<Identity>('/auth/me', { signal }) }
      catch (error) {
        if (error instanceof ApiError && error.status === 401) return null
        throw error
      }
    },
  }),
  projects: queryOptions({ queryKey: ['projects'], queryFn: ({ signal }) => request<Project[]>('/projects', { signal }) }),
  project: (id: string) => queryOptions({
    queryKey: ['projects', id],
    queryFn: ({ signal }) => request<Project>(projectPath(id), { signal }),
  }),
  keys: (id: string) => queryOptions({
    queryKey: ['projects', id, 'keys'],
    queryFn: ({ signal }) => request<Key[]>(keysPath(id), { signal }),
  }),
  system: queryOptions({
    queryKey: ['system'],
    queryFn: ({ signal }) => request<System>('/system', { signal }),
    refetchInterval: 30_000,
  }),
  connections: queryOptions({
    queryKey: ['connections'],
    queryFn: ({ signal }) => request<Connections>('/connections', { signal }),
    staleTime: 60_000,
  }),
}

export function clearIdentity(client: QueryClient) {
  client.setQueryData(meKey, null)
  client.removeQueries({ predicate: ({ queryKey }) => queryKey[0] !== meKey[0] })
}

export function makeQueryClient() {
  const expire = (error: Error) => {
    if (error instanceof ApiError && error.code === 'session_required') clearIdentity(client)
  }
  const client: QueryClient = new QueryClient({
    queryCache: new QueryCache({ onError: expire }),
    mutationCache: new MutationCache({ onError: expire }),
    defaultOptions: { queries: { retry: false, staleTime: 15_000 }, mutations: { retry: false } },
  })
  return client
}
