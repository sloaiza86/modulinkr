import { Cable, Copy, Database, FileKey, Fingerprint, KeyRound, Server, UserRound } from 'lucide-react'
import { FieldDescription } from '@/components/ui/field'
import { toast } from '@/interface/context.js'
import { latestMeasurements } from '@/lib/database-access'
import { Action43 } from './Shared43.jsx'
import { Facts44, OneTime44 } from './integration44shared.jsx'
import { warn } from './integration-task.js'
import t from '@/locales/integrations.catalog'
import messages from '@/locales/messages.catalog'
import services from '@/locales/server-status.catalog'

const d = t.database

function CopyValue({ label, value }) {
    async function copy() {
        try {
            await navigator.clipboard.writeText(String(value))
            toast.add({ type: 'success', title: messages.common.copied })
        } catch {
            warn(t.mqtt.copyError)
        }
    }
    return <Action43 icon={Copy} variant="outline" aria-label={messages.common.copy + ' · ' + label}
        className="refresh44" onClick={copy}/>
}

function ConnectionFields({ title, rows }) {
    return <Facts44 rows={rows.map(([label, value, icon]) => [label, value ?
        <div className="resource44" key={label}>
            <span>{value}</span><CopyValue label={title + ' · ' + label} value={value}/>
        </div> : services.unknown, icon])}/>
}

export function DatabaseConnection({ db, client, filename, password }) {
    return <>
        <div className="client44 dbClient45">
            <section className="grantFacts44">
                <h3>{services.database}</h3>
                <FieldDescription>{d.connection}</FieldDescription>
                <ConnectionFields title={services.database} rows={[
                    [t.mqtt.server, '127.0.0.1', Server], [t.mqtt.port, 5432, Cable],
                    [d.database, db.database, Database], [t.username, client.client_id, UserRound],
                ]}/>
                {password ? <OneTime44 db password={password} copy={<CopyValue label={t.secret} value={password}/>}/>
                    : <FieldDescription>{d.recover}</FieldDescription>}
            </section>
            <section className="assigned44">
                <h3>{d.ssh}</h3>
                <FieldDescription>{d.tunnel}</FieldDescription>
                <ConnectionFields title={d.ssh} rows={[
                    [t.ssh, db.host, Server], [t.mqtt.port, db.port, Cable], [t.sshUser, db.username, UserRound],
                    ...(filename ? [[d.file, filename, FileKey]] : []),
                    [t.hostKey, db.host_key, Fingerprint], [d.fingerprint, client.fingerprint, KeyRound],
                ]}/>
                <FieldDescription>{d.verify}</FieldDescription>
            </section>
        </div>
        <section className="dbQuery45">
            <h3>{d.latest}</h3>
            <FieldDescription>{d.run}</FieldDescription>
            <div className="resource44"><code>{latestMeasurements}</code>
                <CopyValue label={d.latest} value={latestMeasurements}/>
            </div>
        </section>
    </>
}
