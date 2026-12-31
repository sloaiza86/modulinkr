import { useEffect, useState } from 'react';
import { CircleCheckIcon, CircleIcon, EyeIcon, EyeOffIcon } from 'lucide-react';
import { Meter } from '@base-ui/react/meter';
import { FieldDescription } from "@/components/ui/field.tsx";
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from "@/components/ui/input-group.tsx";
import messages from "@/locales/messages.catalog";
import copy from "@/locales/password-strength.catalog.ts";
import { newPasswordIssue } from "@/lib/account-password.ts";
export function AccountPasswordInput({ value, confirmation, helpId, comfortable = false, ...props }) {
    const [visible, setVisible] = useState(false);
    const [score, setScore] = useState(null);
    const issue = newPasswordIssue(value, value);
    const length = Array.from(value).length;
    const acceptable = !issue;
    if (visible && props.disabled)
        setVisible(false);
    useEffect(() => {
        let current = true;
        if (!value || !acceptable)
            return;
        const timer = setTimeout(async () => {
            try {
                const { estimateStrength } = await import("@/lib/password-estimator.ts");
                if (current)
                    setScore(estimateStrength(value));
            }
            catch {
                if (current)
                    setScore(null);
            }
        }, 180);
        return () => { current = false; clearTimeout(timer); };
    }, [value, acceptable]);
    const level = !value ? 0 : !acceptable ? 1 : score ?? 0;
    const label = !level ? copy.noEstimate : [copy.pending, copy.veryWeak, copy.weak, copy.good, copy.strong][level];
    const tone = ['var(--border)', 'var(--destructive)', 'var(--status-warning)', 'var(--metric-warning)', 'var(--status-success)'][level];
    const statuses = [
        [issue === 'passwordTooLong' ? messages.access.passwordTooLong : copy.minLength, length >= 12 && length <= 256],
        [copy.allowedChars, !!value && !Array.from(value).some(character => character.charCodeAt(0) < 32)],
        [copy.matched, !!confirmation && value === confirmation],
    ];
    return <>
    <InputGroup controlSize={comfortable ? 'comfortable' : 'default'}>
      <InputGroupInput autoComplete="new-password" {...props} aria-describedby={[props['aria-describedby'], helpId].filter(Boolean).join(' ')} value={value} onChange={event => { setScore(null); props.onChange?.(event); }} type={visible && !props.disabled ? 'text' : 'password'}/>
      <InputGroupAddon align="inline-end" style={{ marginInlineEnd: 0 }}>
        <InputGroupButton type="button" size="icon-sm" disabled={props.disabled} aria-controls={props.id} aria-label={visible ? messages.login.hidePassword : messages.login.showPassword} onClick={() => setVisible(previous => !previous)}>{visible ? <EyeOffIcon /> : <EyeIcon />}</InputGroupButton>
      </InputGroupAddon>
    </InputGroup>
    <div data-account-meter46="" id={helpId} className="flex min-w-0 flex-col gap-3 text-sm">
      {!value && helpId !== 'own-password-help' ? <FieldDescription>{messages.access.passwordRequirements}</FieldDescription> : <>
        <Meter.Root max={4} value={level} aria-label={copy.strength} aria-valuetext={label} className="flex min-w-0 items-center gap-3">
          <Meter.Track className="flex min-w-0 flex-1 items-center gap-1.5">
            {[1, 2, 3, 4].map(index => <div key={index} className="h-1.5 flex-1 rounded-full transition-colors motion-reduce:transition-none" style={{ backgroundColor: index <= level ? tone : 'var(--border)' }}/>)}
          </Meter.Track>
          <span className="font-medium" aria-live="polite" aria-atomic="true"><span className="sr-only">{copy.strength} </span>{label}</span>
        </Meter.Root>
        <ul className="flex flex-col gap-1.5">{statuses.map(([text, ok]) => <li key={text} className={ok ? 'flex items-center gap-2' : 'flex items-center gap-2 text-muted-foreground'}>
            {ok ? <CircleCheckIcon aria-hidden="true" className="size-4 shrink-0" fill="var(--status-success)" color="var(--background)"/>
                    : <CircleIcon aria-hidden="true" className="size-4 shrink-0" strokeWidth={1.5}/>}
            <span className="sr-only">{ok ? copy.met : copy.pending}</span>{text}
          </li>)}</ul>
        {(level < 4 || helpId === 'own-password-help') && <div className="flex flex-col gap-1"><p className="font-medium">{copy.optionsTitle}</p>
          <FieldDescription>{copy.optionsBody}</FieldDescription></div>}
      </>}
    </div>
  </>;
}
