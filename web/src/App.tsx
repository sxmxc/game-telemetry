import { useLayoutEffect, useState, type CSSProperties } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { Toaster } from 'sonner'
import { queries } from '@/api/client'
import { ErrorNotice, Skeleton } from '@/components/common'
import { Layout, ThemeToggle, Wordmark, type Theme } from '@/components/layout'
import { ConnectionsPage } from '@/pages/connections'
import { LoginPage } from '@/pages/login'
import { ProjectPage } from '@/pages/project'
import { ProjectsPage } from '@/pages/projects'
import { SystemPage } from '@/pages/system'

function initialTheme(): Theme {
  try {
    const value = localStorage.getItem('telemetry-theme')
    if (value === 'dark' || value === 'light') return value
  } catch { /* Browser storage can be disabled. */ }
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function App() {
  const identity = useQuery(queries.me)
  const location = useLocation()
  const [theme, setTheme] = useState(initialTheme)
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])
  function toggle() {
    const next = theme === 'dark' ? 'light' : 'dark'
    setTheme(next)
    try { localStorage.setItem('telemetry-theme', next) } catch { /* Theme still applies to this document. */ }
  }
  const authHeader = <header className="auth-header"><Wordmark /><ThemeToggle theme={theme} toggle={toggle} /></header>
  const account = identity.data
  return <>
    <Routes>
      <Route path="/login" element={<>{authHeader}<LoginPage identity={account} /></>} />
      <Route element={account ? <Layout user={account} theme={theme} toggle={toggle} />
        : identity.isError ? <>{authHeader}<main className="login-main"><ErrorNotice error={identity.error} retry={() => void identity.refetch()} /></main></>
        : identity.isPending ? <>{authHeader}<main className="login-main" aria-busy="true"><Skeleton width="11rem" /></main></>
        : <Navigate to="/login" state={{ from: location.pathname + location.search }} replace />}>
        <Route index element={<Navigate to="/projects" replace />} />
        <Route path="/projects" element={<ProjectsPage />} />
        <Route path="/projects/:projectId" element={<ProjectPage />} />
        <Route path="/system" element={<SystemPage />} />
        <Route path="/connections" element={<ConnectionsPage />} />
        <Route path="*" element={<Navigate to="/projects" replace />} />
      </Route>
    </Routes>
    <Toaster theme={theme} position="bottom-right" duration={2500} visibleToasts={2} closeButton
      style={{ '--normal-bg': 'var(--surface)', '--normal-text': 'var(--foreground)', '--normal-border': 'var(--border)' } as CSSProperties} />
  </>
}
