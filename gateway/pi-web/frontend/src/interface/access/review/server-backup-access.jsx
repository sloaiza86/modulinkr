import { useEffect, useEffectEvent, useId, useRef, useState } from 'react';
import { CheckIcon } from 'lucide-react';
import { Button } from "@/components/ui/button.tsx";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Item, ItemContent, ItemMedia, ItemTitle } from "@/components/ui/item.tsx";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/interface/access/components/ui/select.jsx";
import { Spinner } from "@/components/ui/spinner";
import { backupPost, BackupRequestError, isRestoreStatusAccess } from "@/lib/backup-api.ts";
import { activeLocale } from "@/lib/locale.ts";
import { SetupRequestError } from "@/setup/setup-client";
import { setupCopy } from "@/setup/setup-copy";
import { SshHostDialog } from "@/interface/access/setup/ssh-host-dialog.jsx";
import { SudoAuthorizationDialog } from "@/interface/access/setup/sudo-authorization-dialog.jsx";
import { backupError, backupSettingsLabels } from "@/review/backup-settings-copy";
import { serverAddress, serverDestination } from "@/interface/access/server-address";
import { ServerAddressFields } from "@/interface/access/server-address-fields";

export function ServerBackupAccess({ access, server, onVerified, onExpired, disabled = false, locale = activeLocale,
    verificationVersion = 0, inline = false, detectSource = false, fields: Fields, restoreId, restoreHelp }) {
    const prefix = useId();
    const mounted = useRef(false);
    useEffect(() => {
        mounted.current = true;
        return () => { mounted.current = false; };
    }, []);
    const labels = backupSettingsLabels(locale);
    const setup = setupCopy[locale];
    const modes = ['native', 'compose'].map(value => ({ value, label: labels.serverModes[value] }));
    const sudoCopy = { ...setup, sudoAuthorization: { ...setup.sudoAuthorization, title: labels.sudoTitle } };
    const [addresses, setAddresses] = useState(() => serverAddress(server));
    const { host: serviceHost, address } = serverDestination(addresses);
    const [user, setUser] = useState('');
    const [mode, setMode] = useState(server?.mode ?? 'native');
    const [key, setKey] = useState('');
    const [keyAttempt, setKeyAttempt] = useState(0);
    const [host, setHost] = useState(null);
    const [review, setReview] = useState(null);
    const [sudoRequired, setSudoRequired] = useState(false);
    const [verifiedVersion, setVerifiedVersion] = useState(restoreId && server?.accessId ? verificationVersion : null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const [keyError, setKeyError] = useState('');
    const reportKeyError = useEffectEvent((failure) => {
        if (failure instanceof BackupRequestError && failure.status === 401 && access !== 'session' && onExpired)
            onExpired();
        else
            setKeyError(backupError(failure, access, locale));
    });
    useEffect(() => {
        let active = true;
        void backupPost(access, '/access/key', {}).then(value => {
            if (typeof value.public_key !== 'string' || !value.public_key)
                throw new Error();
            if (active)
                setKey(value.public_key);
        }).catch(failure => { if (active)
            reportKeyError(failure); });
        return () => { active = false; };
    }, [access, keyAttempt]);
    function invalidate() {
        onVerified(null);
        setVerifiedVersion(null);
        setError('');
    }
    async function verify(candidate, password) {
        const fields = {
            address: address.trim(), ssh_user: user.trim(), ssh_fingerprint: candidate.fingerprint,
            sudo_password: password,
        };
        const result = detectSource
            ? await backupPost(access, '/access/source', fields)
            : await backupPost(access, '/access/check', { ...fields, mode });
        if (!mounted.current) return;
        if (result.verified !== true || typeof result.access_id !== 'string' || !result.access_id ||
            (detectSource ? !['native', 'compose'].includes(result.mode) : !isRestoreStatusAccess(result.restore_status)))
            throw new Error();
        if (detectSource) setMode(result.mode);
        setVerifiedVersion(verificationVersion);
        const target = restoreId ? serviceHost : server && address === server.address ? server.host : candidate.host;
        onVerified({ address, host: target, accessId: result.access_id, restoreStatus: result.restore_status, mode: detectSource ? result.mode : mode });
    }
    async function check() {
        setBusy(true);
        setError('');
        try {
            if (host)
                await verify(host, '');
            else {
                const value = await backupPost(access, '/access/host', { address: address.trim() });
                if (!value.host || !/^SHA256:[A-Za-z0-9+/]+={0,2}$/.test(value.fingerprint))
                    throw new Error();
                if (value.trust === 'known')
                    setHost(value);
                else
                    setReview(value);
            }
        }
        catch (failure) {
            const code = failure instanceof Error ? failure.message : '';
            if (failure instanceof BackupRequestError && failure.status === 401 && access !== 'session' && onExpired)
                onExpired();
            else if (code === 'setup_sudo_password_required')
                setSudoRequired(true);
            else {
                if (code === 'setup_ssh_key_unavailable') {
                    setKey('');
                    setKeyAttempt(value => value + 1);
                }
                if (detectSource && ['backup_server_installation_required', 'backup_server_mode_conflict',
                        'backup_transfer_invalid'].includes(code)) {
                    setError(labels.detectionFailed);
                    return;
                }
                const sshErrors = setup.errors;
                setError(Object.hasOwn(sshErrors, code) ? sshErrors[code] : backupError(failure, access, locale));
            }
        }
        finally {
            setBusy(false);
        }
    }
    const locked = disabled || busy;
    const allowCheck = !locked && key && address && (!restoreId || serviceHost) && (!host || user.trim());
    function changeAddresses(next) {
        setAddresses(next);
        setHost(null);
        invalidate();
    }
    const addressFields = restoreId
        ? <ServerAddressFields id={restoreId} locale={locale} value={addresses} disabled={locked}
            help={restoreHelp} onChange={changeAddresses}/>
        : <Field>
            <FieldLabel htmlFor={prefix + '-address'}>{labels.sshAddress}</FieldLabel>
            <Input id={prefix + '-address'} value={addresses.ssh ?? addresses.host} autoCapitalize="none" spellCheck={false}
              disabled={locked} onChange={event => changeAddresses({ host: event.currentTarget.value, ssh: null })}/>
          </Field>;
    return <>
    {Fields ? <Fields fields={{
        restoreId,
        mode, addressFields, allowCheck, user, key, keyError, retryingKey: !!keyAttempt && !key && !keyError, host, verified: verifiedVersion === verificationVersion,
        setup, locked, busy, error, check,
        setMode(value) { setMode(value); invalidate(); },
        setUser(value) { setUser(value); invalidate(); },
        retry() { setKeyError(''); setKeyAttempt(value => value + 1); },
    }}/> : <FieldSet className="min-w-0 gap-4">
    <FieldLegend variant="label">{labels.serverAccess}</FieldLegend>
    <FieldGroup className="max-w-sm">
      <Field>
        <FieldLabel htmlFor={prefix + '-mode'}>{labels.serverMode}</FieldLabel>
        <Select items={modes} value={mode} disabled={locked} onValueChange={value => {
            if (value === null)
                return;
            setMode(value);
            invalidate();
        }}>
          <SelectTrigger id={prefix + '-mode'} className="w-full"><SelectValue /></SelectTrigger>
          <SelectContent>{modes.map(item => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}</SelectContent>
        </Select>
      </Field>
      {addressFields}
      {key ? <Field>
        <FieldLabel htmlFor={prefix + '-key'}>{setup.installSshKey.label}</FieldLabel>
        <Input id={prefix + '-key'} value={key} readOnly spellCheck={false} className="font-mono" aria-describedby={prefix + '-key-help'}/>
        <FieldDescription id={prefix + '-key-help'}>{labels.publicKeyHelp}</FieldDescription>
      </Field> : keyError ? <div className="grid gap-2">
        <FieldError role="alert">{keyError}</FieldError>
        <div><Button type="button" variant="outline" size="sm" onClick={() => { setKeyError(''); setKeyAttempt(value => value + 1); }}>{labels.retry}</Button></div>
      </div> : null}
      {host && <Field>
        <FieldLabel htmlFor={prefix + '-user'}>{setup.sshUser}</FieldLabel>
        <Input id={prefix + '-user'} value={user} autoCapitalize="none" spellCheck={false} disabled={locked} onChange={event => {
                setUser(event.currentTarget.value);
                invalidate();
            }}/>
      </Field>}
      {verifiedVersion === verificationVersion ? <Item variant="outline" role="status"><ItemMedia variant="icon"><CheckIcon className="text-status-success" aria-hidden="true"/></ItemMedia><ItemContent><ItemTitle>{setup.flowReview.sshConnected}</ItemTitle></ItemContent></Item>
            : <div><Button type="button" variant="outline" disabled={!allowCheck} onClick={() => { void check(); }}>
          {busy && <Spinner data-icon="inline-start"/>}{host ? setup.flowReview.checkSsh : setup.flowReview.checkHost}
        </Button></div>}
      {error && <FieldError role="alert">{error}</FieldError>}
    </FieldGroup>
    </FieldSet>}
    {review && <SshHostDialog inline={inline} host={review} copy={setup} onClose={() => setReview(null)} onAccept={async () => { setHost(review); setReview(null); }}/>}
    {sudoRequired && host && <SudoAuthorizationDialog inline={inline} copy={sudoCopy} onCancel={() => setSudoRequired(false)} onContinue={async (password) => {
                try {
                    await verify(host, password);
                    setSudoRequired(false);
                }
                catch (failure) {
                    if (failure instanceof BackupRequestError && failure.status === 401 && access !== 'session' && onExpired) {
                        onExpired();
                        return;
                    }
                    const code = failure instanceof Error ? failure.message : '';
                    if (detectSource && code !== 'setup_sudo_password_invalid') {
                        setSudoRequired(false);
                        setError(labels.detectionFailed);
                        return;
                    }
                    throw new SetupRequestError(code);
                }
            }}/>}
  </>;
}
