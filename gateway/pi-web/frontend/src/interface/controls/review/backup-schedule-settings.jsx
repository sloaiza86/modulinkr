import { labels } from '@/review/backup-settings-copy';
import { workspaceCatalog } from '@/lib/locale';
import scheduleEs from '@/locales/backup-schedule.es.json';
export const copy = workspaceCatalog('backup-schedule', scheduleEs);
const defaultPorts = { sftp: '22', ftps: '21', smb: '445' };
const timePattern = /^(?:[01]\d|2[0-3]):[0-5]\d$/;
const fingerprintPattern = /^SHA256:[A-Za-z0-9+/]{43}$/;
function destinationDraft(saved) {
    return {
        kind: saved?.kind ?? 'none', host: saved?.host ?? '', port: saved ? String(saved.port) : '',
        path: saved?.path ?? '', username: saved?.username ?? '', credential: '', host_fingerprint: saved?.host_fingerprint ?? '',
    };
}
function scheduleDraft(saved) {
    return {
        enabled: saved.enabled, frequency: saved.frequency, weekday: String(saved.weekday ?? 0), time: saved.time,
        timezone: saved.timezone, retention: String(saved.retention), destination: destinationDraft(saved.destination),
        encrypted: saved.encrypted, passphrase: '', confirmation: '',
    };
}
function destinationRequest(draft) {
    if (draft.kind === 'none')
        return null;
    return { kind: draft.kind, host: draft.host.trim(), port: Number(draft.port), path: draft.path,
        username: draft.username, ...(draft.kind === 'sftp' ? { host_fingerprint: draft.host_fingerprint.trim() } : {}) };
}
function canReuseCredential(current, saved) {
    const previous = saved.destination;
    return !!(saved.credential_saved && current && previous && current.kind === previous.kind &&
        current.host.toLowerCase() === previous.host && current.port === previous.port &&
        (current.path.replace(/(.+)\/$/, '$1') === previous.path) && current.username === previous.username &&
        current.host_fingerprint === previous.host_fingerprint);
}
function validate(draft, saved) {
    const errors = {};
    if (!timePattern.test(draft.time))
        errors.time = copy.formErrors.time;
    const retention = Number(draft.retention);
    if (!Number.isInteger(retention) || retention < 1 || retention > 365)
        errors.retention = copy.formErrors.retention;
    const destination = destinationRequest(draft.destination);
    if (destination) {
        if (!destination.host)
            errors.host = copy.formErrors.host;
        if (!Number.isInteger(destination.port) || destination.port < 1 || destination.port > 65535)
            errors.port = copy.formErrors.port;
        if (!destination.path.startsWith('/') || destination.kind === 'smb' && destination.path === '/')
            errors.folder = copy.formErrors.folder;
        if (!destination.username)
            errors.username = copy.formErrors.username;
        if (!draft.destination.credential && !canReuseCredential(destination, saved))
            errors.credential = copy.formErrors.credential;
        if (destination.kind === 'sftp' && !fingerprintPattern.test(destination.host_fingerprint ?? ''))
            errors.fingerprint = copy.formErrors.fingerprint;
    }
    else if (draft.enabled)
        errors.protocol = copy.formErrors.protocol;
    if (draft.encrypted) {
        if (!draft.passphrase && !saved.passphrase_saved)
            errors.passphrase = copy.formErrors.passphrase;
        if (draft.passphrase && draft.passphrase !== draft.confirmation) {
            errors.confirmation = draft.confirmation ? labels.passwordMismatch : copy.formErrors.confirmation;
        }
    }
    return errors;
}
export { scheduleDraft, validate, canReuseCredential, destinationRequest, destinationDraft, defaultPorts };
