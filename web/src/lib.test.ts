import { describe, expect, it } from 'vitest'
import { requestExample } from './lib'
import { ApiError, clearIdentity, makeQueryClient, queries, type Identity } from './api/client'

describe('administration client helpers', () => {
  it('quotes the operator-configured endpoint and uses a fresh event ID', () => {
    const sample = requestExample("https://example.com/their's/v1/events")
    expect(sample).toContain("https://example.com/their'\\''s/v1/events")
    expect(sample).toContain('$(uuidgen)')
    expect(sample).toContain('${TELEMETRY_INGESTION_KEY}')
  })

  it('preserves server field validation and clears private query state on sign-out', () => {
    const error = new ApiError(422, 'validation_error', 'Invalid', [{ path: ['body', 'name'], message: 'Required' }])
    expect(error.field('name')).toBe('Required')
    expect(error.field('label')).toBeUndefined()
    const client = makeQueryClient()
    const user: Identity = { username: 'admin', csrf_token: 'example' }
    client.setQueryData(queries.me.queryKey, () => user)
    client.setQueryData(queries.projects.queryKey, [])
    clearIdentity(client)
    expect(client.getQueryData(queries.me.queryKey)).toBeNull()
    expect(client.getQueryData(queries.projects.queryKey)).toBeUndefined()
  })
})
