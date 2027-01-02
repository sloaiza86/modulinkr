import { useEffect, useState } from 'react'
import { Blocks, Bot, Check, Clock, Hash, History, KeyRound, Link, LockKeyhole, Plus, Server, UserRound } from 'lucide-react'
import { Field, FieldLabel, FieldDescription } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { DirectoryField } from '@/interface/controls/review/mcp-settings.jsx'
import { expiredMcpRequest, integrationError, previewMcp } from '@/interface/integrations'
import { localizedDateFormat } from '@/lib/locale'
import { readAddress, viewerWarning } from '@/lib/viewer-address'
import messages from '@/locales/messages.catalog'
import { mcpAccountLabel, mcpEndpoint } from '@/review/mcp-model'
import { Action43 } from './Shared43.jsx'
import { Copy44, Facts44, Name44, OneTime44, Refresh44 } from './integration44shared.jsx'
import t from '@/locales/integrations.catalog'
import './integration44mcp.css'

const m = t.mcp
const format = localizedDateFormat({dateStyle: 'medium', timeStyle: 'short'})

export function McpActions({ disabled, open }) {
    return <div className="mcpActions44">
        <Action43 id="integration-create" icon={Plus} disabled={disabled} onClick={() => open('manual')}>{m.manual}</Action43>
        <Action43 id="mcp-agent" icon={Bot} variant="outline" disabled={disabled} onClick={() => open('agent')}>{m.automation}</Action43>
        <Action43 id="mcp-registered" icon={Blocks} variant="outline" disabled={disabled} onClick={() => open('registered')}>{m.registered}</Action43>
    </div>
}

function copyRow(label, value, icon) {
    return [label, <div className="resource44" key={label}>
        <span>{value}</span><Copy44 label={label} value={value}/>
    </div>, icon]
}

export function McpServer({ resource, guide, viewerOrigin }) {
    const [configured, setConfigured] = useState(null)
    useEffect(() => {
        if (!resource) return
        const controller = new AbortController()
        readAddress(controller.signal).then(address => {
            if (!controller.signal.aborted) setConfigured(address.configured_origin)
        }).catch(() => {
            if (!controller.signal.aborted) setConfigured('')
        })
        return () => controller.abort()
    }, [resource, viewerOrigin])
    if (!resource) return <FieldDescription>{m.setup}</FieldDescription>
    const warning = configured === null ? '' : viewerWarning(configured, location.origin, viewerOrigin)
    return <>
        <Facts44 rows={[copyRow(m.url, resource, Server), [m.authentication, m.oauth, LockKeyhole]]}/>
        {warning && <FieldDescription role="status">{messages.network.viewerAddress.mcp[warning]}</FieldDescription>}
        {guide && <FieldDescription>{m.connectHelp}</FieldDescription>}
    </>
}

export function McpDetails({ client, directory, state, issued, agent }) {
    const app = directory?.applications.find(a => a.oauth_client_id === client.oauth_client_id)
    const user = directory?.accounts.find(a => a.subject === client.subject)
    const service = agent || !!app?.subject
    const scopes = ['modulinkr.mcp.read']
    if (client.write_points.length) scopes.push('modulinkr.mcp.write')
    const auth = mcpEndpoint(state.issuer, 'auth'), token = mcpEndpoint(state.issuer, 'token')
    const rows = [copyRow(t.mqtt.id, client.oauth_client_id, Hash)]
    if (state.resource) rows.push(copyRow(m.url, state.resource, Server))
    if (auth && !service) rows.push(copyRow(m.authUrl, auth, LockKeyhole))
    if (token) rows.push(copyRow(m.tokenUrl, token, KeyRound))
    rows.push(copyRow(m.scopes, scopes.join(' '), Check))
    return <div className="grantFacts44">
        {issued && <OneTime44 password={issued} label={m.secret} warning={m.once} copy={<Copy44 label={m.secret} value={issued}/>}/>}
        <Facts44 rows={[
            [m.application, app?.name || client.name, Blocks],
            [service ? m.agent : m.user, service ? m.serviceAccount : user ? mcpAccountLabel(user) : client.subject, UserRound],
            [m.historyLabel, client.allow_history ? m.allowed : m.denied, History],
            [m.lastUsed, client.last_used_at == null ? m.unused : format.format(client.last_used_at * 1000), Clock]
        ]}/>
        <h3>{t.mqtt.connection}</h3>
        <Facts44 rows={rows}/>
    </div>
}

export function McpFields44({ directory, draft, change, busy }) {
    const account = directory.accounts.find(a => a.subject === directory.current_subject)
    if (draft.flow === 'direct') return <>
        <Facts44 rows={[
            [m.requester, <bdi key="name">{draft.preview.name}</bdi>, Blocks],
            [m.redirect, <bdi dir="ltr" key="return">{draft.preview.redirect_uri}</bdi>, Link],
            [m.user, account ? mcpAccountLabel(account) : directory.current_subject, UserRound]
        ]}/>
        <FieldDescription>{m.verify}</FieldDescription>
    </>
    return <>
        <Name44 label={draft.flow === 'agent' ? m.agentName : m.appName} name={draft.name} busy={busy} setName={name => change({...draft, name})}/>
        {draft.flow === 'agent' ? <FieldDescription>{m.agentHelp}</FieldDescription> : <>
            <Field>
                <FieldLabel htmlFor="mcp-redirect">{m.redirect}</FieldLabel>
                <Input id="mcp-redirect" type="url" autoComplete="off" disabled={!!busy} value={draft.redirect}
                    onChange={event => change({...draft, redirect: event.target.value})}/>
            </Field>
            {directory.accounts.length ? <DirectoryField id="mcp-account" label={m.user} prompt={m.chooseUser} disabled={!!busy}
                items={directory.accounts.map(a => ({value: a.subject, label: mcpAccountLabel(a)}))}
                value={draft.account} change={account => change({...draft, account, selection: [], history: false})}/>
                : <FieldDescription>{m.noUsers}</FieldDescription>}
        </>}
    </>
}

export function McpPreview44({ request, change, expired }) {
    const [error, fail] = useState('')
    const [attempt, retry] = useState(0)
    useEffect(() => {
        const controller = new AbortController()
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(25000)])
        previewMcp(request, signal).then(preview => {
            if (!controller.signal.aborted) change(draft => ({...draft, preview}))
        }).catch(reason => {
            if (controller.signal.aborted) return
            if (expiredMcpRequest(reason)) expired()
            else fail(integrationError(reason))
        })
        return () => controller.abort()
    }, [request, attempt, change, expired])
    return <div className="heading44" role="status">
        <FieldDescription>{error || m.loading}</FieldDescription>
        {error && <Refresh44 refresh={() => { fail(''); retry(n => n + 1) }}/>}
    </div>
}
