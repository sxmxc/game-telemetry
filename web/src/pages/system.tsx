import { useQuery } from '@tanstack/react-query'
import { RefreshCw } from 'lucide-react'
import { queries, type System } from '@/api/client'
import { ErrorNotice, PageHeading, Status, TableSkeleton } from '@/components/common'
import { Button } from '@/components/ui/button'

type Health = System['services'][string]
const descriptions = {
  api: ['API', 'Administrative and ingestion requests'],
  sqlite: ['SQLite', 'Projects, credentials and sessions'],
  clickhouse: ['ClickHouse', 'Telemetry storage and ingestion readiness'],
  grafana: ['Grafana', 'Analytics and exploration'],
  mcp: ['ClickHouse MCP', 'Read-only agent access'],
}
const states: Record<Health, string> = {
  healthy: 'Healthy', unhealthy: 'Unhealthy', unavailable: 'Unavailable', unconfigured: 'Unconfigured', disabled: 'Disabled',
}

export function SystemPage() {
  const system = useQuery(queries.system)
  return <>
    <PageHeading title="System health" action={<Button variant="outline" disabled={system.isFetching} onClick={() => void system.refetch()}>
      <RefreshCw className={system.isFetching ? 'spin' : undefined} /> Refresh
    </Button>} />
    {system.isError && <ErrorNotice error={system.error} retry={() => void system.refetch()} />}
    {system.isPending && <TableSkeleton headings={['Service', 'Status']} widths={['54%', '35%']} rows={5} />}
    {system.data && <><div className="table-frame">
      <table className="system-table"><thead><tr><th scope="col">Service</th><th scope="col">Status</th></tr></thead>
        <tbody>{Object.entries(descriptions).map(([id, [name, description]]) => {
          const state = system.data.services[id] ?? 'unconfigured'
          return <tr key={id}><td><strong>{name}</strong><span className="service-description">{description}</span></td>
            <td><Status tone={state === 'healthy' ? 'good' : state === 'unavailable' || state === 'unhealthy' ? 'bad' : 'neutral'}>{states[state]}</Status></td></tr>
        })}</tbody>
      </table>
    </div>
      <section className="detail-section" aria-labelledby="settings-title">
        <h2 id="settings-title">Configuration</h2>
        <dl className="setting-list">
          <div><dt>Telemetry retention</dt><dd>{system.data.retention_days} days</dd></div>
          <div><dt>Project activity window</dt><dd>{system.data.activity_window_days} days</dd></div>
          <div><dt>API version</dt><dd><code>{system.data.version}</code></dd></div>
        </dl>
      </section></>}
  </>
}
