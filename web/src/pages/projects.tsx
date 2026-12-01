import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowUpRight, ChevronDown, FolderPlus, Plus, Search } from 'lucide-react'
import { Link, useNavigate, useOutletContext, useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'
import { api, queries, type Identity, type Project } from '@/api/client'
import { ErrorNotice, FormText, InlineError, PageHeading, Pending, Status, TableSkeleton } from '@/components/common'
import { Button } from '@/components/ui/button'
import { FormDialog } from '@/components/ui/dialog'
import { prettyDate } from '@/lib'

const headings = ['Project', 'Status', 'Active keys', 'Last ingestion', '']

export function ProjectStatus({ enabled }: { enabled: boolean }) {
  return <Status tone={enabled ? 'good' : 'neutral'}>{enabled ? 'Enabled' : 'Disabled'}</Status>
}

export function Activity({ project }: { project: Project }) {
  if (project.last_ingestion) return <time dateTime={project.last_ingestion}>{prettyDate(project.last_ingestion)}</time>
  return <span className="muted">{project.activity_status === 'unavailable' ? 'Unavailable' : 'No recent events'}</span>
}

export function ProjectsPage() {
  const user = useOutletContext<Identity>()
  const client = useQueryClient()
  const navigate = useNavigate()
  const list = useQuery(queries.projects)
  const [params, setParams] = useSearchParams()
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const createButton = useRef<HTMLButtonElement>(null)
  const query = params.get('q') ?? ''
  const status = params.get('status') ?? ''
  const filtered = list.data?.filter((project) => {
    const matches = project.name.toLowerCase().includes(query.trim().toLowerCase()) || project.id.includes(query.trim().toLowerCase())
    return matches && (status === '' || project.enabled === (status === 'enabled'))
  })
  const create = useMutation({
    mutationFn: () => api.createProject({ name }, user.csrf_token),
    onSuccess: (project) => {
      void client.invalidateQueries({ queryKey: queries.projects.queryKey })
      setCreating(false)
      toast.success('Project created')
      navigate('/projects/' + project.id)
    },
  })
  function showCreate() {
    create.reset()
    setName('')
    setCreating(true)
  }
  function filter(key: string, value: string) {
    setParams((previous) => {
      const next = new URLSearchParams(previous)
      if (value) next.set(key, value)
      else next.delete(key)
      return next
    }, { replace: true })
  }

  return <>
    <PageHeading title="Projects" action={<Button ref={createButton} onClick={showCreate}><Plus /> Create project</Button>} />
    <div className="toolbar">
      <div className="search-field"><Search size={16} aria-hidden="true" />
        <input type="search" aria-label="Search projects" placeholder="Search projects…" value={query}
          onChange={(event) => filter('q', event.target.value)} />
      </div>
      <div className="select-field">
        <select aria-label="Filter by project status" value={status} onChange={(event) => filter('status', event.target.value)}>
          <option value="">All statuses</option><option value="enabled">Enabled</option><option value="disabled">Disabled</option>
        </select><ChevronDown size={14} aria-hidden="true" />
      </div>
    </div>
    {list.isError && <ErrorNotice error={list.error} retry={() => void list.refetch()} />}
    {list.isPending && <TableSkeleton className="projects-table" headings={headings} widths={['45%', '65%', '32%', '60%', '20%']} />}
    {list.data && <div className="table-frame">
      <div className="table-scroll" tabIndex={0} aria-label="Projects table" role="region">
        <table className="projects-table">
          <thead><tr>{headings.map((heading, index) => <th key={index} scope="col">{heading || <span className="sr-only">Open project</span>}</th>)}</tr></thead>
          <tbody>
            {filtered?.map((project) => <tr key={project.id}>
              <td><Link className="project-name" to={'/projects/' + project.id}>{project.name}</Link><code className="table-id">{project.id}</code></td>
              <td><ProjectStatus enabled={project.enabled} /></td>
              <td className="tabular-nums">{project.active_keys}</td>
              <td><Activity project={project} /></td>
              <td><Button asChild variant="ghost" size="icon"><Link to={'/projects/' + project.id} aria-label={'Open ' + project.name}><ArrowUpRight /></Link></Button></td>
            </tr>)}
            {!filtered?.length && <tr><td colSpan={5} className="empty-cell">
              <div className="empty-state">
                {list.data.length ? <Search size={22} /> : <FolderPlus size={23} />}
                <h2>{list.data.length ? 'No matching projects' : 'No projects yet'}</h2>
                <p>{list.data.length ? 'Try a different search or status.' : 'Create a project to issue its first ingestion key.'}</p>
                {list.data.length ? <Button variant="outline" size="small" onClick={() => setParams({}, { replace: true })}>Clear filters</Button>
                  : <Button variant="outline" size="small" onClick={showCreate}><Plus /> Create project</Button>}
              </div>
            </td></tr>}
          </tbody>
        </table>
      </div>
      <div className="table-footer" aria-live="polite">
        {filtered?.length === list.data.length ? <>{list.data.length} {list.data.length === 1 ? 'project' : 'projects'}</> : <>{filtered?.length} of {list.data.length} projects</>}
      </div>
    </div>}
    <FormDialog open={creating} onOpenChange={setCreating} busy={create.isPending} title="Create project" restoreFocus={() => createButton.current?.focus()}>
      <form className="stack-form dialog-form" onSubmit={(event) => { event.preventDefault(); create.mutate() }}>
        <FormText label="Project name" error={create.error} value={name} onChange={(event) => setName(event.target.value)} />
        <InlineError error={create.error} />
        <div className="dialog-actions">
          <Button type="button" variant="outline" disabled={create.isPending} onClick={() => setCreating(false)}>Cancel</Button>
          <Button disabled={create.isPending || !name.trim()}>
            <Pending pending={create.isPending} idle="Create project">Creating…</Pending>
          </Button>
        </div>
      </form>
    </FormDialog>
  </>
}
