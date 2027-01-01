import { Copy, Download, Hash, LockKeyhole, Server, UserRound, Waypoints, Cable } from 'lucide-react'
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from '@/components/ui/accordion'
import { FieldDescription } from '@/components/ui/field'
import { toast } from '@/interface/context.js'
import { mqttGroups } from '@/review/integration-model'
import { Action43 } from './Shared43.jsx'
import { Facts44, OneTime44 } from './integration44shared.jsx'
import { PointText } from './integration44points.jsx'
import { warn } from './integration-task.js'
import t from '@/locales/integrations.catalog'
import messages from '@/locales/messages.catalog'
import './integration44mqtt.css'

const m = t.mqtt

function Copy44({ label, value }) {
    async function copy() {
        try {
            await navigator.clipboard.writeText(String(value))
            toast.add({ type: 'success', title: messages.common.copied })
        } catch {
            warn(m.copyError)
        }
    }
    return <Action43 icon={Copy} variant="outline" aria-label={messages.common.copy + ' · ' + label}
        className="refresh44" onClick={copy}/>
}

function Topic44({ label, value, context }) {
    if (!value) return null
    return <div className="mqttTopic44">
        <div><span>{label}</span><code>{value}</code></div>
        <Copy44 label={[label, context].filter(Boolean).join(' · ')} value={value}/>
    </div>
}

function Connection44({ state, client, issued }) {
    const rows = [
        [m.server, state.host, Server], [m.port, state.port, Cable],
        [m.protocol, 'MQTT 5', Waypoints], [m.security, 'TLS', LockKeyhole],
        [messages.login.username, client.client_id, UserRound], [m.id, client.client_id, Hash],
    ]
    return <section className="grantFacts44">
        <h3>{m.connection}</h3>
        <Facts44 rows={rows.map(([label, value, icon]) => [label, <div className="resource44" key={label}>
            <span>{value}</span><Copy44 label={label} value={value}/>
        </div>, icon])}/>
        {issued && <OneTime44 password={issued} copy={<Copy44 label={t.secret} value={issued}/>}/>}
        {state.server_ca && <Action43 icon={Download} className="download44" nativeButton={false} variant="outline"
            render={<a href={'data:application/x-pem-file;charset=utf-8,' + encodeURIComponent(state.server_ca)} download="modulinkr-mqtt-ca.pem"/>}>
            {t.download}
        </Action43>}
    </section>
}

function Measurements44({ nodes, client }) {
    return <section>
        <h3>{m.receive}</h3>
        <Topic44 label={m.allData} value={client.filters.data}/>
        <Accordion multiple>
            {nodes.map(group => {
                const first = group[0]
                const node = messages.network.nodeLabel.replace('{id}', String(first.origin))
                const title = first.node_name && first.node_name !== node ? first.node_name + ' · ' + node : node
                return <AccordionItem key={first.origin} value={String(first.origin)}>
                    <AccordionTrigger>{title}</AccordionTrigger>
                    <AccordionContent>
                        <Topic44 label={m.nodeData} value={client.topics[first.key].node_filter} context={title}/>
                        {group.map(p => {
                            const routes = client.topics[p.key]
                            const context = [title, p.name, p.entry_id].join(' · ')
                            return <div key={p.key} className="assignedRow44">
                                <strong>{[p.name, p.unit].filter(Boolean).join(' · ')}</strong>
                                <Topic44 label={m.subscribe} value={routes.data} context={context}/>
                                <Topic44 label={m.variable.replace('{id}', p.entry_id)} value={routes.variable_filter} context={title}/>
                            </div>
                        })}
                    </AccordionContent>
                </AccordionItem>
            })}
        </Accordion>
    </section>
}

function Commands44({ writes, client }) {
    return <section>
        <h3>{m.send}</h3>
        <p>{m.order}</p>
        <Topic44 label={m.allResults} value={client.filters.result}/>
        {writes.map(p => {
            const routes = client.topics[p.key]
            const example = JSON.stringify({ request_id: 'example_1', expires_at: 1700000060, value: p.example_value }, null, 2)
            return <div className="assignedRow44" key={p.key}>
                <PointText p={p}/>
                <Topic44 label={m.result} value={routes.result} context={routes.result}/>
                <Topic44 label={m.publish} value={routes.set} context={routes.set}/>
                {p.example_value !== undefined && <Topic44 label={m.example} value={example} context={routes.set}/>}
            </div>
        })}
        <p>{m.expiry}</p>
    </section>
}

export function MqttClient44({ state, client, points, issued }) {
    const { nodes, writes, missing } = mqttGroups(points, client)
    return <div className="client44 mqttClient44">
        <Connection44 state={state} client={client} issued={issued}/>
        <div className="assigned44">
            {nodes.length > 0 && <Measurements44 nodes={nodes} client={client}/>}
            {writes.length > 0 && <Commands44 writes={writes} client={client}/>}
            {missing && <FieldDescription>{t.missing}</FieldDescription>}
        </div>
    </div>
}
