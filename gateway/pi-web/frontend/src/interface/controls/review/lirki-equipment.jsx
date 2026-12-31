import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { ServerBackupAccess } from '@/interface/access/review/server-backup-access';
import { Task52 } from '@/interface/settings/Work52.jsx';
import { gatewayPost } from '@/lib/workspace-api';
import { accessSession, identityCsrf } from '@/lib/login-api';
import messages from '@/locales/messages.catalog';
import admin from '@/review/admin-copy.catalog';
import { Facts } from './lirki-facts.jsx';
import { actionTitle } from '@/review/lirki-labels';

export default function Equipment(props) {
    const { live, answer, sending, chat, revision, authorizeBackup, onConfirmed, finish } = props;
    const [verified, setVerified] = useState(null);
    const [claimed, setClaimed] = useState(false);
    async function confirm(operation) {
        if (!identityCsrf()) await accessSession();
        const result = await gatewayPost('/api/ai/chat/equipment',
            { chat, revision, operation },
            { 'X-Modulinkr-CSRF': identityCsrf(), 'X-Modulinkr-Command': '1' });
        if (result.confirmed !== true) throw new Error('chat_expired');
        setClaimed(true);
        onConfirmed();
    }
    if (live.fields?.[0]?.type === 'ssh') {
        return <section tabIndex={-1} data-lirki-step="" data-lirki-equipment="" className="work52">
            <h3>{actionTitle(answer.action)}</h3>
            <Facts items={answer.facts}/>
            <ServerBackupAccess inline access="session" server={live.fields[0].server} disabled={sending} onVerified={setVerified}/>
            <div className="taskFoot52">
                <Button variant="outline" type="button" disabled={sending} onClick={finish}>{messages.common.cancel}</Button>
                <Button busy={sending} disabled={!verified} onClick={() => authorizeBackup(verified.address, verified.accessId)}>{admin.actions.next}</Button>
            </div>
        </section>;
    }
    return <Task52 {...props} confirm={confirm} claimed={claimed}/>;
}
