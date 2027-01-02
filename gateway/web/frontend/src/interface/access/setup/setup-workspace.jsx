import { getBackupCopy } from "@/setup/backup-copy";
import { activeLocale } from "@/lib/locale.ts";
import { FirstRadio } from "@/interface/access/setup/first-radio.jsx";
import { WelcomeFilm } from "@/interface/access/setup/welcome-film.jsx";
import { AccountPasswordInput } from "@/interface/access/components/identity/account-password-input.jsx";
import { Badge } from "@/components/ui/badge.tsx";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from "@/components/ui/alert-dialog";
import { newPasswordIssue } from "@/lib/account-password.ts";
import { helpCopy } from "@/help/help-copy.ts";
import { setupTopic } from "@/lib/help-destinations";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from "@/interface/access/components/ui/sheet.jsx";
import { useEffect, useRef, useState } from 'react';
import HelpReader from "@/interface/access/help/reader.jsx";
import { CheckIcon, CircleIcon, CircleQuestionMarkIcon, DownloadIcon, NetworkIcon } from 'lucide-react';
import { brandLogo } from "@/lib/brand";
import { HeaderBrand } from "@/interface/access/components/navigation-header.jsx";
import { AccessSteps } from "@/interface/access/components/access-steps.jsx";
import { LoginPreview } from "@/interface/access/components/login-preview.jsx";
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card.tsx";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Item, ItemContent, ItemDescription, ItemGroup, ItemMedia, ItemTitle } from "@/components/ui/item.tsx";
import { Progress } from "@/interface/access/components/ui/progress.jsx";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/interface/access/components/ui/select.jsx";
import { Spinner } from "@/components/ui/spinner";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs.tsx";
import { downloadCertificate } from "@/lib/download-certificate.ts";
import { NodeConfigurationSteps } from "@/interface/access/review/node-configuration-steps.jsx";
import { BackupSelection } from "@/interface/access/setup/backup-selection.jsx";
import { SetupBackupApply } from "@/interface/access/setup/setup-backup-apply.jsx";
import { SetupCertificateFields } from "@/interface/access/setup/setup-certificate-fields.jsx";
import { gatewayCertificateHost, localCertificate, locales, setupClient, SetupRequestError, waitForSetupLogin } from "@/setup/setup-client";
import { restoreSetupError, setupCopy } from "@/setup/setup-copy";
import { operationCopy } from "@/locales/operations.catalog";
import { Checkbox } from "@/components/ui/checkbox";
import { SetupRadioFields } from "@/setup/setup-radio-fields";
import { radioDefaults, radioRegions, radioSubmission } from "@/setup/setup-radio";
import { SetupInstallationFailure } from "@/interface/access/setup/setup-installation-failure.jsx";
import { SetupEntry } from "@/interface/access/setup/setup-entry.jsx";
import { SshHostDialog } from "@/interface/access/setup/ssh-host-dialog.jsx";
import { SudoAuthorizationDialog } from "@/interface/access/setup/sudo-authorization-dialog.jsx";
import { ServerAddressFields } from "@/interface/access/server-address-fields";
import { destinationRows, serverDestination } from "@/interface/access/server-address";
import { backupSettingsLabels } from "@/review/backup-settings-copy";
const stages = ['gateway', 'radio', 'server', 'account', 'activation'];
const initialDetails = {
    mode: 'native', address: '', sshUser: '', sshFingerprint: '',
    administrator: '', administratorPassword: '', gatewayCertificate: localCertificate, serverCertificate: localCertificate,
};
const hostPattern = /^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*$/i;
const publicDomain = /\.[a-z][a-z0-9-]*$/i;
function validAddress(address, install) {
    if (install || !address.includes('://')) {
        if (!hostPattern.test(address) && !/^\[[0-9a-f:]+\]$/i.test(address))
            return false;
        try {
            return !!new URL('https://' + address).hostname;
        }
        catch {
            return false;
        }
    }
    try {
        const url = new URL(address);
        return url.protocol === 'https:' && !url.username && !url.password && ['/', '/api/v1', '/api/v1/'].includes(url.pathname) && !url.search && !url.hash;
    }
    catch {
        return false;
    }
}
export default function SetupWorkspace({ dark, openLogin }) {
    const client = setupClient;
    const gatewayAddress = location.hostname;
    const [intent, setIntent] = useState(null);
    const [radio, setRadio] = useState(() => radioDefaults(''));
    const [heltec, setHeltec] = useState({ phase: 'checking' });
    const [confirmFlash, setConfirmFlash] = useState(false);
    const [gatewayCode, setGatewayCode] = useState(null);
    const [savedCode, setSavedCode] = useState(false);
    const [restoreSelection, setRestoreSelection] = useState(null);
    const [stage, setStage] = useState('gateway');
    const [scenario, setScenario] = useState('ethernet');
    const [firstRadio, setFirstRadio] = useState(false);
    const [unlocked, setUnlocked] = useState(false);
    const [locale, setLocale] = useState('');
    const [code, setCode] = useState('');
    const [details, setDetails] = useState(initialDetails);
    const [sshOverride, setSshOverride] = useState(null);
    const [connectionChecked, setConnectionChecked] = useState(false);
    const [sshHost, setSshHost] = useState(null);
    const [sshKey, setSshKey] = useState('');
    const [sudoRequired, setSudoRequired] = useState(false);
    const [confirmation, setConfirmation] = useState('');
    const [job, setJob] = useState({ phase: 'checking' });
    const [jobUnavailable, setJobUnavailable] = useState(false);
    const [startupFailure, setStartupFailure] = useState('');
    const [activation, setActivation] = useState('services');
    const [factor, setFactor] = useState(null);
    const [destination, setDestination] = useState('');
    const [loadingSetup, setLoadingSetup] = useState(true);
    const [pendingAction, setPendingAction] = useState(null);
    const busy = pendingAction !== null;
    const [error, setError] = useState('');
    const installer = useRef(null);
    const welcome = useRef(null);
    const heading = useRef(null);
    const sshUserInput = useRef(null);
    const form = useRef(null);
    const copy = setupCopy[locale || 'es'];
    const help = helpCopy[locale || 'es'];
    const labels = copy.flowReview;
    const restoring = intent === 'restore';
    const backupLabels = getBackupCopy(locale || 'es');
    const recoveryText = operationCopy[locale || 'es'];
    const stageNames = restoring ? [copy.gateway, copy.radio.title, backupLabels.checkBackup, backupLabels.restore]
        : [copy.gateway, copy.radio.title, copy.server, labels.account, labels.activation];
    const index = restoring && restoreSelection ? 3 : stages.indexOf(stage === 'heltec' ? 'radio' : stage);
    const flash = heltec.phase === 'install' || heltec.phase === 'update';
    const radioText = copy.heltec;
    const radioReady = Boolean(radio.confirmed && radio.band &&
        (restoring || radio.region && radio.band === radioRegions[radio.region].band));
    const submission = stage === 'radio' && !restoring ? radioSubmission(radio) : null;
    const install = details.mode !== 'existing';
    const dock = details.mode === 'container';
    const addresses = { host: details.address, ssh: install ? sshOverride : null };
    const target = serverDestination(addresses);
    const serverCertificate = install ? { ...details.serverCertificate, host: target.host } : null;
    const targetLabels = backupSettingsLabels(locale || 'es');
    const gatewayAuthority = job.gatewayAuthority;
    const passwordError = error === 'passwordTooShort' || error === 'passwordTooLong' || error === 'passwordCharacters';
    const errorText = error && ((restoring ? restoreSetupError(error, locale || 'es') : undefined)
        ?? labels.errors[error] ?? copy.errors[error] ?? copy.errors.setup_request_failed);
    const visibleError = submission && submission.error === error && 'min' in submission
        ? errorText.replace('{min}', String(submission.min)).replace('{max}', String(submission.max))
          .replace('{field}', submission.field ? copy.radio[submission.field] : '')
        : errorText;
    const serverAction = connectionChecked ? labels.continueAccount : !install ? labels.checkConnection
        : details.sshFingerprint ? labels.checkSsh : labels.checkHost;
    const installationProblem = stage === 'activation' && activation === 'services'
        && (jobUnavailable || job.phase === 'failed' || job.phase === 'uncertain');
    const startupProblem = stage === 'gateway' && Boolean(startupFailure);
    useEffect(() => {
        let active = true;
        async function resume() {
            try {
                const current = await setupClient.status();
                if (!active)
                    return;
                setScenario(current.platform === 'container' ? 'container' : current.nativePc ? 'linux' : 'ethernet');
                setFirstRadio(current.firstRadio === true && current.platform === 'native' && !current.nativePc && !current.locale);
                if (current.welcome) {
                    setLocale(current.welcome.locale);
                    setIntent('new');
                    setJob({ phase: 'ready', gatewayAuthority: current.welcome.gatewayAuthority });
                    setStage('activation');
                    setActivation('complete');
                    return;
                }
                setStartupFailure(current.startupFailure ?? '');
                if (current.startupFailure)
                    return;
                if (!current.locale)
                    return;
                setLocale(current.locale);
                setUnlocked(true);
                try {
                    const job = await setupClient.job();
                    if (!active)
                        return;
                    setIntent('new');
                    setJob(job);
                    setStage('activation');
                    if (job.phase === 'ready') {
                        const factor = await setupClient.activation();
                        if (!active)
                            return;
                        if (factor.step === 'authenticated')
                            setActivation('complete');
                    }
                }
                catch (failure) {
                    if (!(failure instanceof SetupRequestError && failure.message === 'setup_deployment_missing'))
                        throw failure;
                }
            }
            catch (failure) {
                if (!active)
                    return;
                if (failure instanceof SetupRequestError && failure.message === 'setup_closed')
                    window.location.replace('/login');
                else
                    setError(failure instanceof SetupRequestError ? failure.message : 'setup_request_failed');
            }
            finally {
                if (active)
                    setLoadingSetup(false);
            }
        }
        void resume();
        return () => { active = false; };
    }, []);
    useEffect(() => {
        document.title = copy.title;
        document.documentElement.lang = locale || 'es';
    }, [activation, copy.title, labels.login.title, locale]);
    useEffect(() => {
        if (!intent || stage !== 'server' || !install || sshKey)
            return;
        let active = true;
        void client.sshKey().then(result => { if (active)
            setSshKey(result.publicKey); }).catch(failure => {
            if (active)
                setError(failure instanceof SetupRequestError ? failure.message : 'setup_ssh_key_unavailable');
        });
        return () => { active = false; };
    }, [client, install, intent, sshKey, stage]);
    useEffect(() => {
        if (!intent || stage === 'activation' && (activation === 'factor' || activation === 'recovery'))
            return;
        heading.current?.focus();
    }, [activation, intent, stage]);
    useEffect(() => {
        if (!visibleError || !form.current)
            return;
        const target = form.current.querySelector('[aria-invalid="true"], [role="alert"]');
        target?.focus();
    }, [visibleError]);
    useEffect(() => {
        if (stage === 'heltec' && busy && document.activeElement === document.body)
            heading.current?.focus();
    }, [stage, busy]);
    useEffect(() => {
        if (stage !== 'activation' || activation !== 'services' || installationProblem || job.phase === 'ready')
            return;
        let active = true;
        let timer;
        async function poll() {
            try {
                const next = await client.job();
                if (!active)
                    return;
                setJob(next);
                setError('');
                if (next.phase !== 'ready' && next.phase !== 'failed' && next.phase !== 'uncertain') {
                    timer = window.setTimeout(poll, 1000);
                }
            }
            catch (failure) {
                if (!active)
                    return;
                const reason = failure instanceof SetupRequestError ? failure.message : '';
                if (reason === 'setup_session_required') {
                    setRadio(radioDefaults(''));
                    setGatewayCode(null);
                    setUnlocked(false);
                    setStage('gateway');
                    setError(reason);
                }
                else {
                    setJobUnavailable(true);
                }
            }
        }
        timer = window.setTimeout(poll, 1000);
        return () => { active = false; window.clearTimeout(timer); };
    }, [activation, client, installationProblem, job.phase, stage]);
    function go(next) {
        setError('');
        setStage(next);
    }
    async function prepareHeltec(write = false) {
        go('heltec');
        setHeltec({ phase: 'checking' });
        const request = write ? client.prepareRadio(heltec.phase, heltec.id) : client.prepareRadio('check');
        let current = await request;
        while (['queued', 'checking', 'writing', 'verifying'].includes(current.phase)) {
            setHeltec(current);
            await new Promise(resolve => window.setTimeout(resolve, 1000));
            current = await client.prepareRadio();
        }
        setHeltec(current);
        if (current.phase === 'failed') {
            const reason = current.error;
            if (reason === 'setup_radio_ambiguous') throw new SetupRequestError(reason);
            if (reason?.startsWith('radio_image_') || reason === 'radio_partition_layout_unsupported')
                throw new SetupRequestError('setup_radio_package');
            if (reason?.startsWith('radio_gateway_usb_')) throw new SetupRequestError('setup_radio_required');
            throw new SetupRequestError('setup_radio_retry');
        }
    }
    async function downloadAuthority() {
        try {
            await downloadCertificate('/api/setup/gateway-authority');
        }
        catch {
            throw new SetupRequestError('setup_gateway_certificate_unavailable');
        }
    }
    function showActivation(view) {
        setError('');
        setActivation(view);
    }
    function changeDetail(name, value) {
        setError('');
        setDetails(current => ({ ...current, [name]: value }));
    }
    function changeDestination(mode, address) {
        if (mode === 'existing' || details.mode === 'existing') setSshOverride(null);
        setConnectionChecked(false);
        setError('');
        setDetails(current => ({
            ...current, mode, address, sshUser: '', sshFingerprint: '',
            serverCertificate: mode === 'existing' ? null : current.serverCertificate ?? localCertificate,
            administrator: mode === current.mode ? current.administrator : '', administratorPassword: '',
        }));
        setConfirmation('');
    }
    function changeCertificate(field, action) {
        setError('');
        setDetails(current => ({ ...current, [field]: typeof action === 'function' ? action(current[field] ?? localCertificate) : action }));
    }
    function acceptFingerprint(fingerprint) {
        changeDetail('sshFingerprint', fingerprint);
        setSshHost(null);
        window.requestAnimationFrame(() => sshUserInput.current?.focus());
    }
    async function run(operation, action = 'submit') {
        setError('');
        setPendingAction(action);
        try {
            await operation();
        }
        catch (failure) {
            const reason = failure instanceof SetupRequestError ? failure.message : 'setup_request_failed';
            if (reason === 'setup_closed' && activation === 'complete') {
                window.location.replace('/login');
            }
            else if (reason === 'setup_session_required') {
                setRadio(radioDefaults(''));
                setGatewayCode(null);
                setUnlocked(false);
                setStage('gateway');
                setActivation('services');
                setSshKey('');
                setError(reason);
            }
            else {
                if (reason === 'setup_ssh_check_required') {
                    setConnectionChecked(false);
                    setStage('server');
                }
                setError(reason);
            }
        }
        finally {
            setPendingAction(null);
        }
    }
    function certificatesValid() {
        if (gatewayCertificateHost(details.gatewayCertificate.host, gatewayAddress) === null) {
            setError('setup_gateway_host_invalid');
            return false;
        }
        for (const choice of [details.gatewayCertificate, install ? serverCertificate : null]) {
            if (!choice)
                continue;
            const host = choice.host.trim();
            if (choice.mode === 'public_acme' && (!hostPattern.test(host) || !publicDomain.test(host))) {
                setError('setup_acme_public_name_required');
            }
            else if (choice === serverCertificate && host && !validAddress(host, true)) {
                setError('setup_certificate_host_invalid');
            }
            else if (choice.mode === 'organization' && (!choice.certificate || !choice.key)) {
                setError('setup_certificate_files_required');
            }
            else {
                continue;
            }
            return false;
        }
        return true;
    }
    function acceptActivation(state) {
        if (state.step === 'gateway_recovery') {
            setFactor(null);
            setSavedCode(false);
            setGatewayCode(state);
            showActivation('gatewayCode');
            return;
        }
        setGatewayCode(null);
        setFactor(state);
        showActivation(state.step === 'authenticated' ? 'complete' : state.step === 'configure_recovery_codes'
            ? 'recovery' : ['credentials', 'expired', 'error'].includes(state.step) ? 'credentials' : 'factor');
    }
    async function beginActivation() {
        if (activation !== 'credentials') {
            const active = await setupClient.activation();
            if (active.step !== 'credentials') {
                acceptActivation(active);
                return;
            }
        }
        if (!details.administrator || !details.administratorPassword) {
            showActivation('credentials');
            return;
        }
        const active = await setupClient.activate({ username: details.administrator, password: details.administratorPassword }, true);
        changeDetail('administratorPassword', '');
        acceptActivation(active);
        if (active.step === 'credentials')
            setError('setup_credentials_invalid');
    }
    function finishSetup() {
        if (busy || destination)
            return;
        const playback = installer.current ? welcome.current?.start(installer.current) : undefined;
        void run(async () => {
            try {
                // Se registra la pulsación aunque se cierre la pestaña durante la reproducción.
                const [result] = await Promise.all([setupClient.complete(), playback?.started]);
                const next = new URL('/login', result.origin);
                setDestination(next.href);
                const [available] = await Promise.all([waitForSetupLogin(next.href), playback?.finished]);
                if (available && next.origin === location.origin && activeLocale === locale && openLogin)
                    openLogin();
                else
                    window.location.replace(next.href);
            }
            finally {
                playback?.stop();
            }
        }, 'finish');
    }
    async function checkDestination(password = '') {
        await client.preflight({ ...details, address: target.address, sshUser: details.sshUser.trim() }, password);
        setConnectionChecked(true);
        setSudoRequired(false);
    }
    function recoverInstallation(action) {
        void run(async () => {
            if (action === 'prerequisite') {
                setConnectionChecked(false);
                go('server');
                if (!details.address || !details.sshUser || !details.sshFingerprint)
                    return;
                try {
                    await checkDestination();
                }
                catch (failure) {
                    if (!(failure instanceof SetupRequestError && failure.message === 'setup_sudo_password_required'))
                        throw failure;
                    setSudoRequired(true);
                }
                return;
            }
            try {
                setJob(action === 'refresh' ? await client.job() : await client.recover(action));
                setJobUnavailable(false);
            }
            catch (failure) {
                if (failure instanceof SetupRequestError)
                    throw failure;
                setJobUnavailable(true);
            }
        });
    }
    function checkStartup() {
        void run(async () => {
            const current = await client.status();
            setStartupFailure(current.startupFailure ?? '');
            if (!current.startupFailure && current.locale) {
                setLocale(current.locale);
                setUnlocked(true);
                await prepareHeltec();
            }
        });
    }
    function submit(event) {
        event.preventDefault();
        if (busy)
            return;
        if (stage === 'gateway') {
            if (!locale) {
                setError('language_required');
                return;
            }
            if (scenario === 'offline')
                return;
            void run(async () => {
                if (!unlocked) {
                    await client.unlock(code, locale);
                    setUnlocked(true);
                    setCode('');
                }
                else {
                    await client.locale(locale);
                }
                await prepareHeltec();
            });
        }
        else if (stage === 'heltec' && heltec.phase === 'ready') {
            go('radio');
        }
        else if (stage === 'radio') {
            if (!radioReady) return;
            if (submission?.error) { setError(submission.error); return; }
            void run(async () => {
                const result = restoring
                    ? await client.radioHardware({ band: radio.band, confirmed: true })
                    : await client.radio(submission.profile);
                if (result.ok !== true) throw new SetupRequestError('setup_radio_unconfirmed');
                go('server');
            });
        }
        else if (stage === 'server') {
            const { address, host } = target;
            if (!validAddress(host, install) || (install && !validAddress(address, true))) {
                setError(!install && host.includes('://') ? 'url_invalid' : 'host_invalid');
                return;
            }
            if (!connectionChecked) {
                if (!install || details.sshFingerprint) {
                    if (install && !details.sshUser.trim()) {
                        setError('ssh_required');
                        return;
                    }
                    void run(async () => {
                        try {
                            await checkDestination();
                        }
                        catch (failure) {
                            if (!(failure instanceof SetupRequestError && failure.message === 'setup_sudo_password_required'))
                                throw failure;
                            setSudoRequired(true);
                        }
                    });
                    return;
                }
                void run(async () => {
                    if (!sshKey)
                        setSshKey((await client.sshKey()).publicKey);
                    const host = await client.sshHost(address);
                    if (host.trust === 'known')
                        acceptFingerprint(host.fingerprint);
                    else
                        setSshHost(host);
                });
            }
            else if (certificatesValid()) {
                go('account');
            }
        }
        else if (stage === 'activation' && activation === 'credentials') {
            if (!details.administrator.trim() || !details.administratorPassword) {
                setError('account_required');
                return;
            }
            void run(beginActivation, 'credentials');
        }
        else if (stage === 'account') {
            if (!details.administrator.trim() || !details.administratorPassword) {
                setError('account_required');
                return;
            }
            const issue = install && newPasswordIssue(details.administratorPassword, confirmation);
            if (issue) {
                setError(issue === 'mismatch' ? 'setup_demo_password_mismatch' : issue);
                return;
            }
            void run(async () => {
                const next = await client.deploy({ ...details, address: target.address, serverCertificate, sshUser: details.sshUser.trim(),
                    administrator: details.administrator.trim() });
                setDetails(current => ({ ...current, 
                    gatewayCertificate: { ...current.gatewayCertificate, certificate: '', key: '', authority: '' },
                    serverCertificate: current.serverCertificate && { ...current.serverCertificate, certificate: '', key: '', authority: '' } }));
                setConfirmation('');
                setJob(next);
                setJobUnavailable(false);
                setActivation('services');
                go('activation');
            });
        }
    }
    const invalidAddress = error === 'host_invalid' || error === 'setup_certificate_host_invalid' || error === 'setup_acme_public_name_required';
    const addressField = install
        ? <ServerAddressFields id="review-address" locale={locale || 'es'} value={addresses} disabled={busy}
            invalid={invalidAddress ? (sshOverride !== null && validAddress(target.host, true) && !validAddress(target.address, true) ? 'ssh' : 'host') : undefined}
            onChange={value => {
                setSshOverride(value.ssh);
                changeDestination(details.mode, value.host);
            }}/>
        : <Field data-invalid={invalidAddress || error === 'url_invalid' || undefined}>
            <FieldLabel htmlFor="review-address">{targetLabels.serverHost}</FieldLabel>
            <Input id="review-address" placeholder={labels.host} autoCapitalize="none" autoCorrect="off" autoComplete="off" spellCheck={false} required disabled={busy}
              aria-invalid={invalidAddress || error === 'url_invalid' || undefined} aria-describedby={invalidAddress || error === 'url_invalid' ? 'review-setup-error' : undefined}
              value={details.address} onChange={event => changeDestination(details.mode, event.target.value)}/>
          </Field>;
    const summary = labels.summary;
    const destinationType = install ? (dock ? summary.container : summary.native) : summary.existing;
    const serviceLabels = [copy.server, summary.mqtt, summary.radio];
    const serviceResults = [labels.serverReady, labels.mqttReady, labels.radioReady];
    const services = ['server', 'mqtt', 'radio'];
    const title = stage === 'activation' && activation === 'credentials' ? labels.accountExisting : stage === 'gateway' ? startupProblem ? copy.gateway : copy.stages.unlock.title
        : stage === 'heltec' ? radioText.prepare
        : stage === 'radio' ? copy.radio.title
        : stage === 'server' ? labels.serverTitle
            : stage === 'account' ? install ? copy.stages.administrator.title : labels.accountExisting
                : labels.activationTitle;
    return (<>
    <main ref={installer} className="setup-flow-review min-h-svh bg-muted/40 text-foreground">
      <header className="border-b bg-background">
        <div className="mx-auto flex min-h-16 max-w-5xl flex-wrap items-center justify-between gap-x-3 gap-y-1 px-4 py-1 sm:px-8">
          <HeaderBrand dark={dark}/>
          <div className="flex flex-wrap items-center gap-2">
            <Sheet>
              <SheetTrigger render={<Button type="button" variant="ghost"/>}>
                <CircleQuestionMarkIcon data-icon="inline-start"/>{copy.help}
              </SheetTrigger>
              <SheetContent aria-describedby={undefined} closeLabel={help.close} className="gap-0 data-[side=right]:w-full data-[side=right]:sm:max-w-md">
                <SheetHeader className="px-5 pe-14"><SheetTitle>{help.setup}</SheetTitle></SheetHeader>
                <HelpReader key={locale} book="setup" locale={locale || 'es'} topic={setupTopic({
            intent, stage, activation, failed: installationProblem || startupProblem, hasCode: Boolean(code),
            checked: connectionChecked, mode: details.mode, hasAddress: Boolean(details.address),
        })}/>
              </SheetContent>
            </Sheet>
          </div>
        </div>
      </header>

      <div className="journey47" data-phase={stage} data-method={intent || "start"} data-progress={activation}>
        {intent && <><div className="review-node-editor hidden sm:block"><h2>{intent === 'new' ? copy.title : getBackupCopy(locale || 'es').restoreBackup}</h2><NodeConfigurationSteps current={index} labels={stageNames} label={copy.title} completedLabel={labels.confirmed}/></div>
        <p className="m-0 text-sm font-medium text-muted-foreground sm:hidden" aria-current="step">
          {stageNames[index]} · {labels.step.replace('{step}', String(index + 1)).replace('{total}', String(stageNames.length))}
        </p></>}
        {!intent && !startupProblem ? <SetupEntry copy={copy} locale={locale} onLocale={setLocale} onSelect={next => {
                setError('');
                setRestoreSelection(null);
                setRadio(radioDefaults(''));
                setIntent(next);
            }}/> : restoring && stage === 'server' ? (restoreSelection
            ? <SetupBackupApply selection={restoreSelection} copy={copy} locale={locale || 'es'} back={() => setRestoreSelection(null)}/>
            : <BackupSelection copy={copy} locale={locale || 'es'} back={() => go('radio')} next={setRestoreSelection}/>)
            : activation === 'gatewayCode' && gatewayCode ? <Card className="min-w-0 [--card-spacing:--spacing(5)] sm:[--card-spacing:--spacing(8)]">
          <CardHeader>
            <CardTitle><h1 ref={heading} tabIndex={-1} className="text-2xl font-semibold tracking-tight outline-none">{recoveryText.codeTitle}</h1></CardTitle>
            <CardDescription>{recoveryText.codeHelp}</CardDescription>
          </CardHeader>
          <CardContent className="flex min-w-0 flex-col gap-4">
            <code dir="ltr" className="select-all rounded-lg bg-muted p-3 text-sm break-all">{gatewayCode.code}</code>
            <Field orientation="horizontal">
              <Checkbox id="gateway-code-saved" checked={savedCode} disabled={busy} onCheckedChange={value => setSavedCode(value === true)}/>
              <FieldLabel htmlFor="gateway-code-saved">{recoveryText.codeSaved}</FieldLabel>
            </Field>
            {visibleError && <FieldError role="alert">{visibleError}</FieldError>}
          </CardContent>
          <CardFooter className="flex-wrap justify-end gap-2 py-4 sm:py-5">
            <Button disabled={!savedCode || busy} onClick={() => void run(async () => {
              acceptActivation(await setupClient.activate({ gatewayRecovery: gatewayCode.confirmation, saved: true }));
            })}>{busy && <Spinner data-icon="inline-start"/>}{labels.finishSetup}</Button>
          </CardFooter>
        </Card>
            : activation === 'complete' ? <Card aria-labelledby="review-complete-title" className="mx-auto w-full max-w-md [--card-spacing:--spacing(6)]">
          <CardHeader className="justify-items-center gap-3 text-center">
            <CheckIcon aria-hidden className="size-7 text-status-success"/>
            <CardTitle><h1 id="review-complete-title" ref={heading} tabIndex={-1} className="text-2xl font-semibold tracking-tight outline-none">{labels.modulinkrReady}</h1></CardTitle>
            <CardDescription className="text-balance">{labels.signInToGateway}</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col items-center gap-2 text-center">
            {destination ? <Button nativeButton={false} render={<a href={destination}/>}>{labels.goToGateway}</Button>
                    : <Button type="button" disabled={busy} busy={pendingAction === 'finish'} onClick={finishSetup}>{labels.goToGateway}</Button>}
            {gatewayAuthority && !destination && <>
              <Button type="button" variant="link" disabled={busy} busy={pendingAction === 'authority'} onClick={() => void run(downloadAuthority, 'authority')}>
                <DownloadIcon data-icon="inline-start"/>{copy.certificateSetup.downloadAuthority}
              </Button>
              <FieldDescription className="text-center">{copy.certificateSetup.trustHelp}</FieldDescription>
            </>}
            {visibleError && <FieldError role="alert">{visibleError}</FieldError>}
          </CardContent>
        </Card> : stage === 'activation' && (activation === 'factor' || activation === 'recovery') ? <Card className="min-w-0 [--card-spacing:--spacing(6)] sm:[--card-spacing:--spacing(8)]">
          <AccessSteps key={activation} embedded loading={busy} error={visibleError}
            cancelLabel={copy.back} reviewCopy={labels.access} centerVerification submitSize="default"
            submitLabel={activation === 'factor' ? labels.verifyCode : copy.continue} state={factor}
            onRestart={() => showActivation('services')}
            onSubmit={fields => void run(async () => acceptActivation(await setupClient.activate(fields)))}/>
        </Card> : <Card className="min-w-0 [--card-spacing:--spacing(5)] sm:[--card-spacing:--spacing(8)]">
          <form ref={form} onSubmit={submit} noValidate aria-labelledby="review-title" aria-busy={busy} className="flex min-w-0 flex-col gap-5 sm:gap-6">
            <CardHeader>
              <CardTitle><h1 id="review-title" ref={heading} tabIndex={-1} className="text-2xl font-semibold tracking-tight outline-none">{title}</h1></CardTitle>
              {stage === 'radio' && <CardDescription>{restoring ? copy.radio.restoreDescription : copy.radio.description}</CardDescription>}
              {stage === 'account' && <CardDescription>{install ? labels.accountDescription : labels.existingDescription}</CardDescription>}
            </CardHeader>
            <CardContent>
              <FieldGroup className="gap-5">
                {startupProblem && <SetupInstallationFailure job={{ phase: 'failed', failedStage: startupFailure }} copy={copy} gateway install={false} offline={false} busy={busy} onAction={checkStartup}/>}
                {stage === 'gateway' && !startupProblem && <>
                  <Field data-invalid={error === 'language_required' || undefined}>
                    <FieldLabel htmlFor="review-language">{copy.language}</FieldLabel>
                    <Select value={locale} items={locales} disabled={busy || loadingSetup} onValueChange={value => { if (value) {
                    setLocale(value);
                    setError('');
                } }}>
                      <SelectTrigger id="review-language" className="w-full" aria-invalid={error === 'language_required' || undefined}><SelectValue placeholder={copy.selectLanguage}/></SelectTrigger>
                      <SelectContent align="start" alignItemWithTrigger={false}><SelectGroup>
                        {Object.entries(locales).map(([key, label]) => <SelectItem key={key} value={key}>{label}</SelectItem>)}
                      </SelectGroup></SelectContent>
                    </Select>
                  </Field>
                  <Item variant="outline">
                    <ItemMedia variant="icon"><NetworkIcon aria-hidden/></ItemMedia>
                    <ItemContent className="min-w-0">
                      <ItemTitle className="flex-wrap gap-y-1">
                        {scenario === 'container' ? copy.containerGateway : scenario === 'linux' ? radioText.linux : copy.nativeGateway}
                        <Badge wrap variant={scenario === 'offline' ? 'destructive' : 'success'}>
                          {scenario === 'offline' ? labels.offline : labels.connected}
                        </Badge>
                      </ItemTitle>
                      <ItemDescription className="line-clamp-none">{scenario === 'container' ? labels.containerNetwork : scenario === 'offline'
                        ? labels.hotspotHelp : gatewayAddress}</ItemDescription>
                    </ItemContent>
                  </Item>
                  {scenario !== 'offline' && (unlocked ? <FieldDescription>{labels.gatewayUnlocked}</FieldDescription> : <Field data-invalid={error === 'setup_code_invalid' || undefined}>
                    <FieldLabel htmlFor="review-code">{copy.code}</FieldLabel>
                    <Input id="review-code" value={code} required disabled={busy} inputMode="numeric" maxLength={8} autoComplete="one-time-code" className="tabular-nums" aria-describedby="review-code-help" aria-invalid={error === 'setup_code_invalid' || undefined} onChange={event => { setCode(event.target.value.replace(/\D/g, '')); setError(''); }}/>
                    <FieldDescription id="review-code-help">{scenario === 'container' ? labels.consoleCode : scenario === 'linux' ? radioText.terminalCode : labels.oledCode}</FieldDescription>
                  </Field>)}
                  {firstRadio && !unlocked && scenario === 'ethernet' && <FirstRadio copy={copy} busy={busy}/>}
                </>}

                {stage === 'heltec' && !visibleError && <Item variant="outline" role="status" aria-atomic="true">
                  <ItemMedia variant="icon">{busy ? <Spinner/> : heltec.phase === 'ready' ? <CheckIcon/> : <CircleQuestionMarkIcon/>}</ItemMedia>
                  <ItemContent className="min-w-0 wrap-anywhere">
                    <ItemTitle>{heltec.phase === 'ready' ? radioText.ready : heltec.phase === 'install' ? radioText.unknown
                      : heltec.phase === 'update' ? radioText.older : heltec.phase === 'writing' ? radioText.writing
                      : heltec.phase === 'verifying' ? radioText.verifying : radioText.checking}</ItemTitle>
                    {heltec.port && <ItemDescription className="line-clamp-none">{heltec.port}</ItemDescription>}
                    {heltec.installed && <ItemDescription className="line-clamp-none">{radioText.installed.replace('{version}', heltec.installed)}</ItemDescription>}
                    {flash && <ItemDescription className="line-clamp-none">{radioText.available.replace('{version}', heltec.available)}</ItemDescription>}
                    {busy && <ItemDescription className="line-clamp-none">{radioText.keepConnected}</ItemDescription>}
                  </ItemContent>
                </Item>}
                {stage === 'heltec' && flash && <FieldDescription>{heltec.phase === 'install' ? radioText.identify : radioText.updateHelp}</FieldDescription>}
                {stage === 'radio' && <SetupRadioFields draft={radio} restore={restoring} busy={busy} copy={copy}
                  invalid={submission?.error === error ? submission.field ?? (error === 'setup_radio_channel_invalid' ? 'frequency_hz' : undefined) : undefined}
                  onChange={value => { setError(''); setRadio(value); }}/>}
                {stage === 'server' && <>
                  <Tabs value={install ? 'new' : 'existing'} onValueChange={value => changeDestination(value === 'new' ? 'native' : 'existing', '')} className="gap-5">
                    <div className="-m-1 min-w-0 overflow-x-auto p-1">
                      <TabsList aria-label={copy.server} className="max-w-full max-md:[&_[role=tab]]:wrap-anywhere max-md:[&_[role=tab]]:whitespace-normal max-md:[&_[role=tab]]:text-balance">
                        <TabsTrigger value="new" disabled={busy}>{labels.installNew}</TabsTrigger>
                        <TabsTrigger value="existing" disabled={busy}>{labels.linkExisting}</TabsTrigger>
                      </TabsList>
                    </div>
                    <TabsContent value="new"><FieldGroup className="gap-5">
                      <Field>
                        <FieldLabel htmlFor="review-mode">{labels.installType}</FieldLabel>
                        <Select value={details.mode} items={copy.modes} disabled={busy} onValueChange={value => { if (value)
                    changeDestination(value, details.address); }}>
                          <SelectTrigger id="review-mode" className="w-full" aria-describedby="review-mode-help"><SelectValue /></SelectTrigger>
                          <SelectContent align="start" alignItemWithTrigger={false}><SelectGroup>
                            {['native', 'container'].map(value => <SelectItem key={value} value={value}>{copy.modes[value]}</SelectItem>)}
                          </SelectGroup></SelectContent>
                        </Select>
                        <FieldDescription id="review-mode-help">{copy.modeHelp[details.mode]}</FieldDescription>
                      </Field>
                      {install && addressField}
                      {sshKey && !connectionChecked && <Field>
                        <FieldLabel htmlFor="review-install-ssh-key">{copy.installSshKey.label}</FieldLabel>
                        <Input id="review-install-ssh-key" className="font-mono" readOnly value={sshKey} aria-describedby="review-install-ssh-key-help" spellCheck={false}/>
                        <FieldDescription id="review-install-ssh-key-help">{copy.installSshKey.help}</FieldDescription>
                      </Field>}
                      {details.sshFingerprint && <Item variant="outline">
                        <ItemMedia variant="icon"><CheckIcon className="text-status-success" aria-hidden/></ItemMedia>
                        <ItemContent><ItemTitle>{connectionChecked ? labels.sshConnected : labels.hostTrusted}</ItemTitle>
                          {connectionChecked && dock && <ItemDescription>{labels.dockerReady}</ItemDescription>}
                        </ItemContent>
                      </Item>}
                      {details.sshFingerprint && !connectionChecked && <>
                        <Field>
                          <FieldLabel htmlFor="review-ssh-user">{copy.sshUser}</FieldLabel>
                          <Input id="review-ssh-user" ref={sshUserInput} autoComplete="off" autoCapitalize="none" required value={details.sshUser} onChange={event => changeDetail('sshUser', event.target.value)}/>
                        </Field>
                      </>}
                    </FieldGroup></TabsContent>
                    <TabsContent value="existing"><FieldGroup className="gap-5">
                      {!install && addressField}
                      {connectionChecked && <Item variant="outline">
                        <ItemMedia variant="icon"><CheckIcon className="text-status-success" aria-hidden/></ItemMedia>
                        <ItemContent><ItemTitle>{labels.enrollmentChecked}</ItemTitle></ItemContent>
                      </Item>}
                    </FieldGroup></TabsContent>
                  </Tabs>
                  <section aria-labelledby="review-certificates" className="grid min-w-0 gap-4 border-t pt-5">
                    <h2 id="review-certificates" className="text-base font-semibold">{labels.certificates}</h2>
                    <div className={install ? 'grid min-w-0 gap-5 sm:grid-cols-2' : 'grid min-w-0 gap-4'}
                      data-paired-tls={install && details.gatewayCertificate.mode === serverCertificate.mode ? serverCertificate.mode : undefined}>
                      <section aria-labelledby="review-gateway-https" className="grid min-w-0 content-start gap-3">
                        <h3 id="review-gateway-https" className="text-sm font-medium">{copy.certificateSetup.gateway.title}</h3>
                        <SetupCertificateFields role="gateway" copy={copy} value={details.gatewayCertificate} fallbackHost={gatewayAddress} helpBelowAddress onChange={value => changeCertificate('gatewayCertificate', value)}/>
                      </section>
                      <section aria-labelledby="review-server-https" className="grid min-w-0 content-start gap-3">
                        <h3 id="review-server-https" className="text-sm font-medium">{copy.certificateSetup.server.title}</h3>
                        {install ? <SetupCertificateFields role="server" copy={copy} value={serverCertificate} helpBelowAddress onChange={value => changeCertificate('serverCertificate', value)}/>
                        : <FieldDescription>{labels.keepServerTls}</FieldDescription>}
                      </section>
                    </div>
                  </section>
                </>}

                {(stage === 'account' || stage === 'activation' && activation === 'credentials') && <>
                  {stage === 'account' && <Item variant="outline">
                    <ItemContent><ItemTitle>{destinationType}</ItemTitle>
                      {install && target.address !== target.host
                        ? destinationRows(targetLabels, target).map(([label, value]) => <ItemDescription key={label} className="line-clamp-none break-words">{label} · {value}</ItemDescription>)
                        : <ItemDescription className="line-clamp-none break-all">{target.host}</ItemDescription>}
                      <ItemDescription className="line-clamp-none">{copy.gateway} · {summary[details.gatewayCertificate.mode]}</ItemDescription>
                      <ItemDescription className="line-clamp-none">{copy.server} · {install ? summary[serverCertificate.mode] : summary.current}</ItemDescription>
                    </ItemContent>
                  </Item>}
                  <Field>
                    <FieldLabel htmlFor="review-administrator">{copy.administrator}</FieldLabel>
                    <Input id="review-administrator" autoComplete="username" required value={details.administrator} onChange={event => changeDetail('administrator', event.target.value)}/>
                  </Field>
                  <Field data-invalid={passwordError || undefined}>
                    <FieldLabel htmlFor="review-password">{copy.administratorPassword}</FieldLabel>
                    {stage === 'account' && install ? <>
                      <AccountPasswordInput id="review-password" helpId="review-password-help" required aria-invalid={passwordError || undefined} aria-describedby={passwordError ? 'review-password-error' : undefined} value={details.administratorPassword} confirmation={confirmation} onChange={event => changeDetail('administratorPassword', event.target.value)}/>
                      {passwordError && <FieldError role="alert" id="review-password-error">{visibleError}</FieldError>}
                    </> : <Input id="review-password" type="password" autoComplete="current-password" required value={details.administratorPassword} onChange={event => changeDetail('administratorPassword', event.target.value)}/>}
                  </Field>
                  {stage === 'account' && install && <Field data-invalid={error === 'setup_demo_password_mismatch' || undefined}>
                    <FieldLabel htmlFor="review-confirm">{copy.demo.confirmPassword}</FieldLabel>
                    <Input id="review-confirm" type="password" autoComplete="new-password" required aria-invalid={error === 'setup_demo_password_mismatch' || undefined} value={confirmation} onChange={event => { setConfirmation(event.target.value); setError(''); }}/>
                  </Field>}
                </>}

                {stage === 'activation' && activation === 'services' && <>
                  <div aria-live="polite">
                    {!installationProblem && <>
                      <div className="setup-progress-symbol" aria-hidden="true" data-ready={job.phase === 'ready' || undefined}>
                        <svg className="activation50" viewBox="0 0 256 256" focusable="false" aria-hidden="true" color={dark ? "#FAF9F5" : "#0A171D"}><path data-step30="3" fill="currentColor" fillRule="evenodd" d="M16 110 L16 79 C16 65 19 54 25 45 L80 100 L80 156 L62 156 C55.33 156 49.67 153.67 45 149 L23 127 C18.33 122.33 16 116.67 16 110 Z"/><path data-step30="0" fill="#FBBD01" fillRule="evenodd" d="M110 16 L79 16 C65 16 54 19 45 25 L100 80 L156 80 L156 62 C156 55.33 153.67 49.67 149 45 L127 23 C122.33 18.33 116.67 16 110 16 Z"/><path data-step30="1" fill="currentColor" fillRule="evenodd" d="M240 146 L240 177 C240 191 237 202 231 211 L176 156 L176 100 L194 100 C200.67 100 206.33 102.33 211 107 L233 129 C237.67 133.67 240 139.33 240 146 Z"/><path data-step30="2" fill="currentColor" fillRule="evenodd" d="M146 240 L177 240 C191 240 202 237 211 231 L156 176 L100 176 L100 194 C100 200.67 102.33 206.33 107 211 L129 233 C133.67 237.67 139.33 240 146 240 Z"/></svg>
                      </div>
                      <p id="review-progress-label" className="text-center text-sm font-medium">{!install && job.phase === 'installing' ? labels.linking
                            : copy.phases[job.phase]}</p>
                      <Progress locale={locale || 'es'} aria-labelledby="review-progress-label" value={job.phase === 'ready' ? 100 : null} className="mt-2 [&[data-indeterminate]_[data-slot=progress-indicator]]:w-full [&[data-indeterminate]_[data-slot=progress-indicator]]:motion-safe:animate-pulse"/>
                    </>}
                    {installationProblem && <SetupInstallationFailure job={job} copy={copy} busy={busy} install={install} offline={jobUnavailable} onAction={recoverInstallation}/>}
                    <ItemGroup aria-label={labels.activation} className="mt-3">
                      {serviceLabels.map((label, position) => {
                        const complete = job.phase === 'ready' || job.confirmed?.includes(services[position]);
                        const current = !installationProblem && !complete && job.phase === 'connecting';
                        return <Item key={label} role="listitem" size="sm" variant="outline">
                          <ItemMedia variant="icon">{complete ? <CheckIcon className="text-status-success" aria-hidden/>
                                : current ? <Spinner aria-hidden/> : <CircleIcon className="text-muted-foreground" aria-hidden/>}</ItemMedia>
                          <ItemContent><ItemTitle>{label}</ItemTitle></ItemContent>
                          <Badge wrap variant={complete ? 'success' : 'secondary'}>
                            {complete ? serviceResults[position] : current ? labels.checking : labels.pending}
                          </Badge>
                        </Item>;
                    })}
                    </ItemGroup>
                  </div>
                </>}
                {visibleError && !(stage === 'account' && install && passwordError) && <FieldError id="review-setup-error" role="alert" tabIndex={-1}>{visibleError}</FieldError>}
              </FieldGroup>
            </CardContent>
            {!installationProblem && !startupProblem && <CardFooter className="flex-wrap justify-end gap-2 py-4 sm:py-5">
              {stage === 'gateway' && <>
                <Button type="button" variant="outline" disabled={busy} onClick={() => { setError(''); setIntent(null); }}>{copy.back}</Button>
                <Button type="submit" disabled={scenario === 'offline' || busy || loadingSetup}>
                  {busy && <Spinner data-icon="inline-start"/>}{unlocked ? copy.continue : labels.unlock}
                </Button>
              </>}
              {stage === 'heltec' && <>
                <Button type="button" variant="outline" disabled={busy} onClick={() => go('gateway')}>{copy.back}</Button>
                {!busy && heltec.phase !== 'ready' && <Button type="button" variant={flash ? 'outline' : 'default'}
                  onClick={() => void run(() => prepareHeltec())}>{radioText.checkAgain}</Button>}
                {flash && <AlertDialog open={confirmFlash} onOpenChange={setConfirmFlash}>
                  <AlertDialogTrigger data-slot="button" disabled={busy} render={<Button type="button"/>}>{radioText[heltec.phase]}</AlertDialogTrigger>
                  <AlertDialogContent className="max-h-[90svh] overflow-y-auto wrap-anywhere">
                    <AlertDialogHeader>
                      <AlertDialogTitle>{radioText[heltec.phase]}</AlertDialogTitle>
                      <AlertDialogDescription>{radioText.confirm.replace('{port}', heltec.port).replace('{version}', heltec.available)}</AlertDialogDescription>
                    </AlertDialogHeader>
                    <AlertDialogFooter>
                      <AlertDialogCancel>{copy.sshCheck.cancel}</AlertDialogCancel>
                      <AlertDialogAction type="button" variant="destructive" disabled={busy} onClick={() => {
                          setConfirmFlash(false);
                          void run(() => prepareHeltec(true));
                      }}>{radioText[heltec.phase]}</AlertDialogAction>
                    </AlertDialogFooter>
                  </AlertDialogContent>
                </AlertDialog>}
                {heltec.phase === 'ready' && <Button type="submit" disabled={busy}>{radioText.continueToNetwork}</Button>}
              </>}
              {stage === 'radio' && <>
                <Button type="button" variant="outline" disabled={busy} onClick={() => go('heltec')}>{copy.back}</Button>
                <Button type="submit" disabled={busy || !radioReady}>{busy && <Spinner data-icon="inline-start"/>}{restoring ? copy.continue : labels.continueServer}</Button>
              </>}
              {stage === 'server' && <>
                <Button type="button" variant="outline" disabled={busy} onClick={() => go('radio')}>{copy.back}</Button>
                <Button type="submit" disabled={busy}>{busy && <Spinner data-icon="inline-start"/>}{serverAction}</Button>
              </>}
              {stage === 'account' && <>
                <Button type="button" variant="outline" disabled={busy} onClick={() => go('server')}>{copy.back}</Button>
                <Button type="submit" disabled={busy}>{busy && <Spinner data-icon="inline-start"/>}
                  {install ? labels.createAndInstall : labels.linkServer}
                </Button>
              </>}
              {stage === 'activation' && activation === 'credentials' &&
                        <Button type="submit" disabled={busy} busy={pendingAction === 'credentials'}>{labels.verifyAccess}</Button>}
              {stage === 'activation' && activation === 'services' && <Button type="button" disabled={job.phase !== 'ready' || busy} busy={pendingAction === 'services'} onClick={() => void run(beginActivation, 'services')}>{install ? labels.configureFactor : labels.verifyAccess}</Button>}
            </CardFooter>}
          </form>
        </Card>}
      </div>
      {sudoRequired && <SudoAuthorizationDialog copy={copy} onCancel={() => setSudoRequired(false)} onContinue={async (password) => {
                try {
                    await checkDestination(password);
                }
                catch (failure) {
                    const reason = failure instanceof SetupRequestError ? failure.message : '';
                    if (reason === 'setup_sudo_password_invalid' || !reason)
                        throw failure;
                    setSudoRequired(false);
                    await run(async () => { throw failure; });
                }
            }}/>}
      {sshHost && <SshHostDialog key={sshHost.host} host={sshHost} copy={copy} onClose={() => setSshHost(null)} onAccept={async (expected) => {
                const result = await client.sshTrust(sshHost.host, sshHost.fingerprint, expected);
                acceptFingerprint(result.fingerprint);
            }}/>}
    </main>
    {activation === 'complete' && <WelcomeFilm ref={welcome} locale={locale || 'es'}><main className="login47" data-step="login" inert>
        <section className="left47">
          <img className="signature47" src={brandLogo(dark)} alt=""/>
          <div className="form47"><LoginPreview logo={brandLogo(dark)} state="idle" still copy={labels.login}/></div>
        </section>
        <div className="city47" aria-hidden="true"/>
      </main></WelcomeFilm>}
    </>);
}
