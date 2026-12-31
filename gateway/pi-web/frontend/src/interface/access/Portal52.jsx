import './access.css';
import ServerRecovery from "@/interface/access/review/server-recovery.jsx";
import { WifiRecovery } from "@/interface/access/components/wifi-recovery.jsx";
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { FieldError } from "@/components/ui/field.tsx";
import { getBackupCopy } from "@/setup/backup-copy";
import { buttonVariants } from "@/components/ui/button-variants";
import { Sun, Moon, TriangleAlertIcon } from 'lucide-react';
import { Button } from "@/components/ui/button.tsx";
import { LoginPreview } from "@/interface/access/components/login-preview.jsx";
import { PasswordRecoveryPreview } from "@/interface/access/review/password-recovery-preview.jsx";
import { AccessSteps } from "@/interface/access/components/access-steps.jsx";
import { brandLogo } from "@/lib/brand";
import SetupWorkspace from "@/interface/access/setup/setup-workspace.jsx";
import { activeLocale } from "@/lib/locale.ts";
import c from "@/locales/interface.catalog";
import messages from "@/locales/messages.catalog";
import { useAppearance, applyTheme } from "@/lib/appearance";
import { useAccess, leaveSession } from "./use-access";
import { recoveryRequest } from "@/lib/login-api";
import { downloadCertificate } from "@/lib/download-certificate";
import { toast } from "@/components/ui/toast-manager";
import { Toaster } from "./components/ui/toast";
import { WorkspaceLoading } from "@/components/ui/workspace-loading";

function Theme({ dark, change }) {
    const Icon = dark ? Sun : Moon;
    return <Button className="theme47" aria-label={dark ? c.themeLight : c.themeDark} variant="outline" size="icon" onClick={() => change(!dark)}><Icon aria-hidden/></Button>;
}
function Login({ dark }) {
    const ref = useRef(null);
    const logo = brandLogo(dark);
    const session = useAccess();
    const { step, access, state, error } = session;
    useEffect(() => {
        if (state !== 'credentials') return;
        const id = toast.add({
            id: 'login-credentials', type: 'error', priority: 'high',
            title: messages.login.credentialsTitle, description: messages.login.credentialsError,
            data: { icon: TriangleAlertIcon, variant: 'destructive' }, timeout: 6000,
        });
        return () => { toast.close(id); };
    }, [state]);
    useEffect(() => {
        document.title = messages.login.pageTitle;
        const title = ref.current?.querySelector('h1');
        if (title) {
            title.tabIndex = -1;
            title.focus({ preventScroll: true });
        }
    }, [step]);
    if (session.entering) return <WorkspaceLoading />;
    const certificate = () => downloadCertificate('/cert').catch(() => {
        toast.add({ type: 'error', title: messages.login.certificateUnavailableTitle, description: messages.login.certificateUnavailableError });
    });
    return <main className="login47" data-step={step}>
   <section className="left47">
    <img className="signature47" src={logo} alt={messages.login.brand}/>
    <div key={step} ref={ref} className="form47">
     {step === 'login' ? <LoginPreview logo={logo} state={state} onEditPreview={session.reset}
       onSubmitPreview={(username, password) => session.submit({ username, password }, true)}
       onForgotPassword={session.requestRecovery} onCertificatePreview={certificate}/> :
      step === 'forgot' ? <PasswordRecoveryPreview logo={logo} delivery={session.delivery}
       onBack={session.back} requestEmail={email => recoveryRequest('request', {email})}/> :
      <AccessSteps logo={logo} centerVerification state={access} error={error} loading={state === 'loading'}
       onRestart={session.restart} onSubmit={fields => session.submit(fields)}/>}
     {step === 'login' && error && <div className="issue52"><FieldError role="alert">{error}</FieldError>
      {session.providerUnavailable && <a data-slot="button" className={buttonVariants({ variant: 'link' })} href="/recover-server">{getBackupCopy(activeLocale).recoverServer}</a>}
     </div>}
    </div>
   </section>
   <div className="city47" aria-hidden="true"/>
 </main>;
}
function LogoutFailed({ dark }) {
  const [retrying, setRetrying] = useState(false)
  return <main className="failed52">
    <section>
      <img src={brandLogo(dark)} alt={messages.login.brand} />
      <FieldError role="alert">{messages.access.logoutFailed}</FieldError>
      <Button busy={retrying} onClick={() => {
        setRetrying(true)
        void leaveSession().catch(() => setRetrying(false))
      }}>
        {retrying ? messages.login.submitting : messages.login.retry}
      </Button>
    </section>
  </main>
}

export function Portal({ screen, invalidOrigin }) {
    const preferences = useAppearance();
    const dark = preferences.resolved === 'dark';
    useLayoutEffect(() => { applyTheme(preferences.resolved); }, [preferences.resolved]);
    const theme = <Theme dark={dark} change={value => preferences.setTheme(value ? 'dark' : 'light')}/>;
    if (invalidOrigin) return <main className="login47" data-step="invalid-origin">
      <section className="left47">
        <img className="signature47" src={brandLogo(dark)} alt={messages.login.brand}/>
        <div className="form47"><FieldError role="alert">{messages.access.invalidOrigin}</FieldError></div>
      </section>
      <div className="city47" aria-hidden="true"/>
    </main>;
    if (screen === 'server' || screen === 'wifi')
        return <div className="recover47">{theme}{screen === 'server' ? <ServerRecovery logo={brandLogo(dark)}/> : <WifiRecovery logo={brandLogo(dark)}/>}</div>;
    return <>
      {screen === 'login' ? <Login dark={dark}/> : screen === 'logout' ? <LogoutFailed dark={dark}/> :
       <SetupWorkspace dark={dark} openLogin={() => location.replace('/login')}/>}
      {theme}
      <Toaster timeout={6000} limit={1} label={messages.login.notifications} closeLabel={messages.login.closeError}/>
    </>;
}

