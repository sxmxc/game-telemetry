import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Activity, ChevronRight, ExternalLink, FolderKanban, LogOut, Moon, Plug, Radio, Sun } from 'lucide-react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { clearIdentity, api, queries, type Identity } from '@/api/client'
import { toast } from 'sonner'
import { Button } from './ui/button'

export type Theme = 'light' | 'dark'

export function ThemeToggle({ theme, toggle }: { theme: Theme; toggle: () => void }) {
  const label = theme === 'light' ? 'Switch to dark theme' : 'Switch to light theme'
  return <Button variant="ghost" size="icon" onClick={toggle} aria-label={label} title={label}>
    {theme === 'light' ? <Moon /> : <Sun />}
  </Button>
}

export function Wordmark() {
  return <span className="wordmark"><span className="brand-icon"><Activity size={19} strokeWidth={2.2} /></span>Telemetry</span>
}

const nav = [
  { label: 'Projects', to: '/projects', Icon: FolderKanban },
  { label: 'System health', to: '/system', Icon: Radio },
  { label: 'Connections', to: '/connections', Icon: Plug },
]

export function Layout({ user, theme, toggle }: { user: Identity; theme: Theme; toggle: () => void }) {
  const connection = useQuery(queries.connections)
  const client = useQueryClient()
  const location = useLocation()
  const path = location.pathname
  const active = nav.find(({ to }) => path.startsWith(to))
  const isDetail = path.startsWith('/projects/')
  const logout = useMutation({
    mutationFn: () => api.logout(user.csrf_token),
    onSuccess: () => clearIdentity(client),
    onError: (error) => toast.error(error.message),
  })

  return <div className="shell">
    <a className="skip-link" href="#main-content">Skip to content</a>
    <aside className="sidebar">
      <Link className="sidebar-brand" to="/projects" aria-label="Telemetry projects"><Wordmark /></Link>
      <nav className="main-nav" aria-label="Main navigation">
        {nav.map(({ label, to, Icon }) => <NavLink key={to} to={to} className="nav-link"><Icon size={17} />{label}</NavLink>)}
        {connection.data?.grafana_url && <a className="nav-link grafana-nav" href={connection.data.grafana_url} target="_blank" rel="noreferrer">
          <ExternalLink size={17} /><span>Open Grafana</span>
        </a>}
      </nav>
      <div className="account">
        <span className="avatar" aria-hidden="true">{user.username.at(0)?.toUpperCase()}</span>
        <div className="account-name"><strong title={user.username}>{user.username}</strong><span>Administrator</span></div>
        <Button variant="ghost" size="icon" aria-label="Sign out" title="Sign out" disabled={logout.isPending} onClick={() => logout.mutate()}><LogOut /></Button>
      </div>
    </aside>
    <div className="workspace">
      <header className="topbar">
        <nav className="breadcrumbs" aria-label="Breadcrumb">
          <span className="muted crumb-root">Administration</span><ChevronRight size={14} className="crumb-root" />
          {isDetail ? <><Link to="/projects">Projects</Link><ChevronRight size={14} /><span aria-current="page">Project details</span></>
            : <span aria-current="page">{active?.label}</span>}
        </nav>
        <div className="topbar-actions"><ThemeToggle theme={theme} toggle={toggle} />
          <Button className="mobile-signout" variant="ghost" size="icon" aria-label="Sign out" title="Sign out" disabled={logout.isPending} onClick={() => logout.mutate()}><LogOut /></Button>
        </div>
      </header>
      <main className="page-content" id="main-content"><Outlet context={user} /></main>
    </div>
  </div>
}
