import { useQuery } from '@tanstack/react-query'
import { ExternalLink } from 'lucide-react'
import { queries } from '@/api/client'
import { CodeBlock, CopyButton, ErrorNotice, PageHeading, Skeleton, Status } from '@/components/common'
import { Button } from '@/components/ui/button'
import { requestExample } from '@/lib'

export function ConnectionsPage() {
  const connections = useQuery(queries.connections)
  const data = connections.data
  return <>
    <PageHeading title="Connections" />
    {connections.isError && <ErrorNotice error={connections.error} retry={() => void connections.refetch()} />}
    <section className="connection-section">
      <div className="section-heading"><h2>HTTP ingestion</h2>
        <Button variant="ghost" size="small" asChild><a href="/docs" target="_blank" rel="noreferrer">API reference <ExternalLink /></a></Button></div>
      {connections.isPending && <Skeleton width="70%" />}
      {data && <>
        <div className="endpoint"><span className="method">POST</span><code>{data.ingestion_url}</code><CopyButton value={data.ingestion_url} label="Copy ingestion endpoint" /></div>
        <CodeBlock label="cURL example" value={requestExample(data.ingestion_url)} />
      </>}
    </section>
    <section className="connection-section">
      <div className="section-heading"><h2>Grafana</h2>
        {data?.grafana_url && <Button asChild variant="outline" size="small"><a href={data.grafana_url} target="_blank" rel="noreferrer">Open Grafana <ExternalLink /></a></Button>}
      </div>
      {connections.isPending && <Skeleton width="50%" />}
      {data?.grafana_url && <div className="endpoint"><code>{data.grafana_url}</code><CopyButton value={data.grafana_url} label="Copy Grafana URL" /></div>}
      {data && !data.grafana_url && <Status>Unconfigured</Status>}
    </section>
    <section className="connection-section">
      <div className="section-heading"><h2>ClickHouse MCP</h2></div>
      {connections.isPending && <Skeleton width="50%" />}
      {data?.mcp_url && <>
        <p className="connection-note">Use Streamable HTTP and your deployment’s MCP bearer token.</p>
        <div className="endpoint"><code>{data.mcp_url}</code><CopyButton value={data.mcp_url} label="Copy MCP URL" /></div>
        <CodeBlock label="MCP client configuration" value={JSON.stringify({ mcpServers: {
          telemetry: { type: 'http', url: data.mcp_url, headers: { Authorization: 'Bearer <MCP_TOKEN>' } },
        } }, null, 2)} />
      </>}
      {data && !data.mcp_url && <Status>Disabled</Status>}
    </section>
  </>
}
