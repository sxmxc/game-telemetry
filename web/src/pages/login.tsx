import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowRight } from 'lucide-react'
import { Navigate, useLocation } from 'react-router-dom'
import { api, ApiError, queries, type Identity } from '@/api/client'
import { Field, InlineError, Pending } from '@/components/common'
import { Button } from '@/components/ui/button'

export function LoginPage({ identity }: { identity: Identity | null | undefined }) {
  const client = useQueryClient()
  const location = useLocation()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const login = useMutation({
    mutationFn: () => api.login({ username, password }),
    gcTime: 0,
    onSuccess: (user) => { setPassword(''); client.setQueryData(queries.me.queryKey, user) },
  })
  const from = (location.state as { from?: string } | null)?.from
  if (identity) return <Navigate to={from?.startsWith('/projects') || from === '/system' || from === '/connections' ? from : '/projects'} replace />
  const errors = login.error instanceof ApiError ? login.error : null
  return <main className="login-main" id="main-content">
    <section className="login-panel" aria-labelledby="login-title">
      <div className="login-heading"><h1 id="login-title">Sign in</h1><p>Use your administrator credentials.</p></div>
      <form className="stack-form" onSubmit={(event) => { event.preventDefault(); login.mutate() }}>
        <Field label="Username" autoComplete="username" required maxLength={120} value={username}
          error={errors?.field('username')} onChange={(event) => setUsername(event.target.value)} />
        <Field label="Password" type="password" autoComplete="current-password" required maxLength={512} value={password}
          error={errors?.field('password')} onChange={(event) => setPassword(event.target.value)} />
        <InlineError error={login.error} />
        <Button className="login-submit" disabled={login.isPending}>
          <Pending pending={login.isPending} idle={<>Sign in <ArrowRight /></>}>Signing in…</Pending>
        </Button>
      </form>
    </section>
  </main>
}
