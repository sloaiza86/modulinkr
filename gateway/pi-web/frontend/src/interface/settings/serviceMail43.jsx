import { accessSession, identityCsrf } from '@/lib/login-api';
import { operationUuid } from '@/lib/operation-uuid';
import { gatewayPost, GatewayRequestError } from '@/lib/workspace-api';
import { toast } from "@/interface/context.js";
import { useRef, useState } from 'react';
import { Mail, Save, Send } from 'lucide-react';
import { Card, CardContent } from "@/components/ui/card.tsx";
import { Field, FieldLabel } from "@/components/ui/field.tsx";
import { Alert, AlertTitle, AlertDescription } from "@/components/ui/alert.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/interface/controls/components/ui/select.jsx";
import mail from "@/review/smtp-copy.catalog.ts";
import { connectionsCopy as l } from "@/interface/settings/services43.catalog.js";
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { Header, Line43 } from "@/interface/settings/serviceForms43.jsx";
import { badMail, badPort, hostname, fieldProps, useTask, notify } from "@/interface/settings/service-form.js";
const items = Object.entries(mail.security).map(([value, label]) => ({ value, label }));
function draftFrom({ password_configured: _passwordConfigured, port, ...rest }) {
    return { ...rest, port: String(port), password: '' };
}
async function postSmtp(path, values) {
    await accessSession();
    return gatewayPost('/api/smtp' + path, values, { 'X-Modulinkr-CSRF': identityCsrf() });
}
export function Mail43({ onDirty, initial }) {
    const [saved, setSaved] = useState(initial);
    const credentials = saved.settings.password_configured;
    const configured = saved.state === 'configured';
    const testRequest = useRef(null);
    const t = useTask(() => draftFrom(initial.settings), onDirty);
    const { base, draft, dirty, busy, response } = t;
    const [recipient, to] = useState('');
    const user = draft.username.trim();
    const keep = user && credentials && user === base.username && draft.host.trim() === base.host && draft.port === base.port && draft.security === base.security;
    const save = e => {
        e.preventDefault();
        if (!dirty || busy)
            return;
        t.run('save', {
            'smtp-host': !hostname(draft.host.trim()) && l.hostHint,
            'smtp-port': badPort(draft.port) && l.portHint,
            'smtp-password': user && !keep && !draft.password && l.passHint,
            'smtp-sender_address': badMail(draft.sender_address) && l.emailHint
        }, async () => {
            const { password, ...fields } = draft;
            try {
                const result = await postSmtp('', {
                    ...fields, revision: saved.revision, port: Number(fields.port),
                    ...(user && password ? { password } : {}),
                });
                setSaved(result);
                t.setSaved(draftFrom(result.settings));
                testRequest.current = null;
                notify(l.mailSaved);
            } catch (reason) {
                notify(mail.errors[reason.message] ?? mail.saveFailed, 'error');
                return false;
            }
        });
    };
    const send = e => {
        e.preventDefault();
        if (dirty || busy || !configured || !recipient.trim())
            return;
        t.display(null);
        t.run('send', { 'smtp-recipient': badMail(recipient) && l.emailHint }, async () => {
            const target = recipient.trim();
            const key = JSON.stringify([saved.revision, target]);
            const id = testRequest.current?.key === key ? testRequest.current.id : operationUuid().replaceAll('-', '');
            testRequest.current = { key, id };
            try {
                const result = await postSmtp('/test', { revision: saved.revision, recipient: target, request_id: id });
                if (result.state !== 'accepted') throw new Error('smtp_test_unknown');
                testRequest.current = null;
            } catch (reason) {
                if (reason instanceof GatewayRequestError && reason.status < 500) testRequest.current = null;
                t.display(mail.errors[reason.message] ?? mail.testFailed);
                return false;
            }
            toast.add({ type: 'success', title: mail.accepted, description: mail.acceptanceHelp, timeout: 6000 });
        });
    };
    const line = (name, attrs = {}) => <Line43 name={name} id={'smtp-' + name} label={mail.fields[name]} state={t} {...attrs}/>;
    return <div className="services43"><Card className="svcPage43">
  <div className="svcGrid43">
   <form className="svcArea43" onSubmit={save} noValidate>
    <Header title={mail.server}><Badge variant={dirty || !configured ? 'secondary' : 'success'}>{dirty ? l.changes : mail.states[saved.state]}</Badge></Header>
    <CardContent className="svcStack43">
     <div className="svcMailTop43">
      {line('host', { required: true })}
      {line('port', { type: 'port', required: true })}
      <Field className="svcField43">
       <FieldLabel htmlFor="smtp-security">{mail.fields.security}</FieldLabel>
       <Select items={items} value={draft.security} disabled={!!busy} onValueChange={v => v && t.change('security', v)}>
        <SelectTrigger id="smtp-security"><SelectValue /></SelectTrigger>
        <SelectContent>{items.map(i => <SelectItem key={i.value} value={i.value}>{i.label}</SelectItem>)}</SelectContent>
       </Select>
      </Field>
     </div>
     <div className="svcPair43">
      {line('username', { limit: 254 })}
      {line('password', { type: 'password', limit: 1024, disabled: !user, help: keep ? mail.passwordSaved : undefined, required: !!user && !keep })}
     </div>
     <section className="svcSender43">
      <h3>{l.sender}</h3>
      <div className="svcPair43">
       {line('sender_address', { type: 'email', required: true, limit: 254 })}
       {line('sender_name', { limit: 120 })}
      </div>
     </section>
     <div className="actions43">
      <Action43 type="submit" icon={Save} {...fieldProps(t, 'save')} disabled={!dirty || !!busy}>{mail.save}</Action43>
     </div>
    </CardContent>
   </form>
   <form className="svcArea43" onSubmit={send} noValidate>
    <Header title={mail.test}/>
    <CardContent className="svcStack43">
     <div className="svcEnvelope43"><Mail aria-hidden="true"/><div><strong>{base.sender_name || l.sender}</strong><span>{base.sender_address}</span></div></div>
     {line('recipient', { state: { ...t, draft: { recipient }, change: (_, v) => { to(v); t.display(null); }, errors: recipient.trim() && !badMail(recipient) ? {} : t.errors }, required: true, type: 'email', limit: 254 })}
     <div className="actions43">
      <Action43 type="submit" icon={Send} variant="outline" {...fieldProps(t, 'send')} disabled={!configured || dirty || !!busy || !recipient.trim()}>{mail.send}</Action43>
     </div>
     {response !== null ? <Alert variant="destructive">
      <AlertTitle>{mail.testFailed}</AlertTitle>
      {response !== mail.testFailed && <AlertDescription>{response}</AlertDescription>}
     </Alert> : <p className="serviceHelp43" aria-live="polite">{dirty ? mail.saveChangesBeforeTest : configured ? mail.acceptanceHelp : mail.saveBeforeTest}</p>}
    </CardContent>
   </form>
  </div>
 </Card></div>;
}
