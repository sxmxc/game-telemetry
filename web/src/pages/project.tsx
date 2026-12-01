import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ExternalLink, Pencil } from 'lucide-react'
import { Navigate, useOutletContext, useParams } from 'react-router-dom'
import { toast } from 'sonner'
import { api, queries, type Identity, type Project } from '@/api/client'
import { CodeBlock, CopyButton, ErrorNotice, FormText, InlineError, PageHeading, Pending, Skeleton, TableSkeleton } from '@/components/common'
import { Button } from '@/components/ui/button'
import { ConfirmDialog, FormDialog } from '@/components/ui/dialog'
import { Keys } from '@/components/keys'
import { prettyDate, requestExample } from '@/lib'
import { Activity, ProjectStatus } from './projects'

export function ProjectPage() {
  const { projectId } = useParams()
  return projectId ? <ProjectDetails key={projectId} id={projectId} /> : <Navigate to="/projects" replace />
}

function ProjectDetails({ id }: { id: string }) {
  const { csrf_token: csrf } = useOutletContext<Identity>()
  const project = useQuery(queries.project(id))
  const connections = useQuery(queries.connections)
  return <>
    {project.isError && <ErrorNotice error={project.error} retry={() => void project.refetch()} />}
    {project.isPending && <>
      <PageHeading title="Project details" />
      <div className="project-summary" aria-busy="true"><Skeleton width="10rem" /><Skeleton width="7rem" /><Skeleton width="8rem" /></div>
      <section className="detail-section"><div className="section-heading"><h2>Ingestion keys</h2></div>
        <TableSkeleton headings={['Label', 'Prefix', 'Status', 'Created', 'Actions']} widths={['70%', '60%', '65%', '50%', '60%']} rows={2} />
      </section>
    </>}
    {project.data && <>
      <Overview project={project.data} csrf={csrf} />
      <Keys project={id} csrf={csrf} />
      <section className="detail-section" aria-labelledby="ingest-title">
        <div className="section-heading"><h2 id="ingest-title">HTTP ingestion</h2>
          <Button asChild variant="ghost" size="small"><a href="/docs" target="_blank" rel="noreferrer">API reference <ExternalLink /></a></Button>
        </div>
        {connections.isError && <ErrorNotice error={connections.error} retry={() => void connections.refetch()} />}
        {connections.isPending && <Skeleton width="55%" />}
        {connections.data && <><div className="endpoint"><span className="method">POST</span><code>{connections.data.ingestion_url}</code>
          <CopyButton value={connections.data.ingestion_url} label="Copy ingestion endpoint" /></div>
          <CodeBlock label="cURL example" value={requestExample(connections.data.ingestion_url)} /></>}
      </section>
    </>}
  </>
}

function Overview({ project, csrf }: { project: Project; csrf: string }) {
  const client = useQueryClient()
  const [dialog, setDialog] = useState<'rename' | 'disable' | null>(null)
  const [name, setName] = useState(project.name)
  const renameButton = useRef<HTMLButtonElement>(null)
  const toggleButton = useRef<HTMLButtonElement>(null)
  const update = useMutation({
    mutationFn: (body: { name: string } | { enabled: boolean }) => api.changeProject(project.id, body, csrf),
    onSuccess: (updated, body) => {
      client.setQueryData(queries.project(project.id).queryKey, {
        ...updated, last_ingestion: project.last_ingestion, activity_status: project.activity_status,
      })
      void client.invalidateQueries({ queryKey: queries.projects.queryKey })
      setDialog(null)
      toast.success('name' in body ? 'Project renamed' : updated.enabled ? 'Project enabled' : 'Project disabled')
    },
  })
  return <>
    <PageHeading title={project.name} action={<Button variant="outline" className="project-action" ref={renameButton} onClick={() => {
      update.reset(); setName(project.name); setDialog('rename')
    }}><Pencil /> Rename project</Button>} />
    <div className="project-summary">
      <div><span>Project ID</span><div className="project-id"><code>{project.id}</code><CopyButton value={project.id} label="Copy project ID" /></div></div>
      <div><span>Status</span><ProjectStatus enabled={project.enabled} /></div>
      <div><span>Last ingestion</span><Activity project={project} /></div>
      <div><span>Created</span><time dateTime={project.created_at}>{prettyDate(project.created_at)}</time></div>
    </div>
    <div className="project-control">
      <div><strong>Ingestion access</strong><p>{project.enabled ? 'Active keys can submit events.' : 'This project is rejecting new events.'}</p></div>
      <Button variant="outline" size="small" ref={toggleButton} disabled={update.isPending} onClick={() => {
        update.reset()
        if (project.enabled) setDialog('disable')
        else update.mutate({ enabled: true })
      }}><Pending pending={update.isPending && !dialog} idle={project.enabled ? 'Disable project' : 'Enable project'}>Enabling…</Pending></Button>
    </div>
    {!dialog && <InlineError error={update.error} />}
    <FormDialog open={dialog === 'rename'} onOpenChange={(open) => { if (!open) setDialog(null) }} title="Rename project"
      busy={update.isPending} restoreFocus={() => renameButton.current?.focus()}>
      <form className="stack-form dialog-form" onSubmit={(event) => { event.preventDefault(); update.mutate({ name }) }}>
        <FormText label="Project name" error={update.error} value={name} onChange={(event) => setName(event.target.value)} />
        <InlineError error={update.error} />
        <div className="dialog-actions"><Button type="button" variant="outline" disabled={update.isPending} onClick={() => setDialog(null)}>Cancel</Button>
          <Button disabled={update.isPending || !name.trim() || name.trim() === project.name}>
            <Pending pending={update.isPending} idle="Save name">Saving…</Pending>
          </Button></div>
      </form>
    </FormDialog>
    {dialog === 'disable' && <ConfirmDialog title="Disable project"
      description={`All keys for “${project.name}” will lose ingestion access until you enable the project again. Historical events remain available.`}
      onClose={() => setDialog(null)} onSubmit={() => update.mutate({ enabled: false })} busy={update.isPending}
      error={update.error?.message} restoreFocus={() => toggleButton.current?.focus()}>
      <Pending pending={update.isPending} idle="Disable project">Disabling…</Pending>
    </ConfirmDialog>}
  </>
}
