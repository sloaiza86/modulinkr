import { useRef, useState } from 'react';
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/interface/access/components/ui/dialog.jsx";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Spinner } from "@/components/ui/spinner";
const algorithmNames = {
    'ssh-ed25519': 'Ed25519', 'ssh-rsa': 'RSA',
    'ecdsa-sha2-nistp256': 'ECDSA P-256', 'ecdsa-sha2-nistp384': 'ECDSA P-384', 'ecdsa-sha2-nistp521': 'ECDSA P-521',
};
export function SshHostDialog({ host, copy, onClose, onAccept, inline = false }) {
    const [verify, setVerify] = useState(host.trust === 'changed');
    const [expected, setExpected] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const verifyButton = useRef(null);
    const expectedInput = useRef(null);
    const value = expected.trim();
    const matches = value === host.fingerprint;
    const mismatch = !!value && !matches;
    const confirm = async (fingerprint) => {
        setBusy(true);
        setError('');
        try {
            await onAccept(fingerprint);
        }
        catch (failure) {
            const reason = failure instanceof Error ? failure.message : 'setup_request_failed';
            setError(copy.errors[reason] ?? copy.errors.setup_request_failed);
        }
        finally {
            setBusy(false);
        }
    };
    const body = <>
    <div className="grid gap-1">
      <p className="font-medium">{copy.sshCheck.presented} · {algorithmNames[host.algorithm] ?? host.algorithm}</p>
      <p className="break-all font-mono text-xs">{host.fingerprint}</p>
    </div>
    <Alert>
      <AlertTitle>{copy.sshCheck.warningTitle}</AlertTitle>
      <AlertDescription>{host.trust === 'changed' ? copy.sshCheck.changed : copy.sshCheck.warning}</AlertDescription>
    </Alert>
    {verify && (<Field data-invalid={mismatch || undefined}>
        <FieldLabel htmlFor="setup-expected-ssh">{copy.sshCheck.expected}</FieldLabel>
        <Input id="setup-expected-ssh" ref={expectedInput} value={expected} aria-invalid={mismatch || undefined} aria-describedby="setup-expected-ssh-help" autoCapitalize="none" spellCheck={false} autoComplete="off" onChange={event => { setExpected(event.target.value); setError(''); }}/>
        <FieldDescription id="setup-expected-ssh-help" aria-live="polite">
          {matches ? copy.sshCheck.matches : mismatch ? copy.sshCheck.mismatch : copy.sshCheck.help}
        </FieldDescription>
      </Field>)}
    {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
    <DialogFooter>
      <Button type="button" variant="outline" disabled={busy} onClick={onClose}>{copy.sshCheck.cancel}</Button>
      {verify
            ? <Button type="button" disabled={!matches || busy} onClick={() => void confirm(value)}>
          {busy && <Spinner data-icon="inline-start"/>}{copy.continue}
        </Button>
            : <>
          <Button type="button" variant="outline" disabled={busy} onClick={() => void confirm(null)}>
            {busy && <Spinner data-icon="inline-start"/>}{copy.sshCheck.trust}
          </Button>
          <Button type="button" ref={verifyButton} disabled={busy} onClick={() => {
                    setVerify(true);
                    requestAnimationFrame(() => expectedInput.current?.focus());
                }}>{copy.sshCheck.verify}</Button>
        </>}
    </DialogFooter>
  </>;
    if (inline)
        return <div role="group" className="flex min-w-0 flex-col gap-3 rounded-lg border p-3">
    <h4 className="font-semibold">{host.trust === 'changed' ? copy.sshCheck.changedTitle : copy.sshCheck.title}</h4>
    <p className="text-muted-foreground">{host.host}:{host.port}</p>
    {body}
  </div>;
    return (<Dialog open onOpenChange={open => { if (!open && !busy)
        onClose(); }}>
      <DialogContent showCloseButton={false} initialFocus={verify ? expectedInput : verifyButton} className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{host.trust === 'changed' ? copy.sshCheck.changedTitle : copy.sshCheck.title}</DialogTitle>
          <DialogDescription>{host.host}:{host.port}</DialogDescription>
        </DialogHeader>
        {body}
      </DialogContent>
    </Dialog>);
}
