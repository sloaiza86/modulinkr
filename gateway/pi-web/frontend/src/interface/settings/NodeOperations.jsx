import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { useGatewayResource } from '@/hooks/use-gateway-resource'
import { useSession } from '@/interface/session'
import { activeLocale } from '@/lib/locale'
import { operationText } from '@/lib/node-operations'
import { workspaceNavigationEvent } from '@/lib/workspace-navigation'
import labels from '@/locales/node-operations.catalog'
import firmware from '@/review/firmware-campaign-copy.catalog'
import { ConfigurationTransfer } from './Transfer42.jsx'

function openRead(origin, id) {
  const url = new URL(location.pathname, location.href)
  url.search = new URLSearchParams({ screen: 'settings', section: 'nodes', tab: 'edit', readNode: origin, readId: id })
  history.pushState(null, '', url)
  window.dispatchEvent(new Event(workspaceNavigationEvent))
}

export function JobResult({ job, read, onOpen, enabled = true }) {
  const [following, follow] = useState(false)
  if (!job?.outcome) return null
  const result = operationText(job, read)
  const date = new Date((job.updated_ts || job.created_ts) * 1000)
  return <Alert role="status" className="my-2 min-w-0">
    <AlertDescription className="flex flex-col items-start gap-1 wrap-anywhere">
      <strong>{result.heading}</strong>
      <time dateTime={date.toISOString()}>{date.toLocaleString(activeLocale)} · {labels.reference.replace('{id}', String(job.id))}</time>
      {result.action && <span>{result.action}</span>}
      {job.viva && (following
        ? <ConfigurationTransfer reading={read} local={false} progress={{transport:job.transport,
            description:job.outcome === 'pending' ? labels.pending : read ? labels.receiving : labels.transferring,
            value:job.total_fragments ? Math.floor(100 * job.received_fragments / job.total_fragments) : null}}
            onClose={() => follow(false)}/>
        : <Button type="button" size="sm" variant="outline" onClick={() => follow(true)}>{firmware.viewProgress}</Button>)}
      {read && job.outcome === 'received' && <Button type="button" size="sm" variant="outline"
        disabled={!enabled} onClick={() => onOpen ? onOpen(job.id) : openRead(job.origin, job.id)}>{labels.open}</Button>}
    </AlertDescription>
  </Alert>
}

export function NodeOperations({ origin }) {
  const { access } = useSession()
  const enabled = origin > 0 && origin < 255 && access.allowed('nodes.configure')
  const query = new URLSearchParams(location.search)
  const target = query.get('detailNode') === String(origin) && /^(read|write):(\d+)$/.exec(query.get('configuration'))
  const read = target?.[1] === 'read'
  const path = target ? '/api/config/lora/' + (read ? 'leer/' : '') + 'estado?id=' + target[2]
    : '/api/config/lora/ultima?origin=' + origin
  const status = useGatewayResource(enabled ? path : null, 3000, undefined, {clearOnDenied:true})
  const data = status.data
  if (!enabled || !data || data.origin !== origin) return null
  return target ? <JobResult job={data} read={read}/> : <>
    <JobResult job={data.envio} read={false}/>
    <JobResult job={data.lectura} read={true}/>
  </>
}
