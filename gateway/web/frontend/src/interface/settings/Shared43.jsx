import { Button } from "@/components/ui/button.tsx";
import { Spinner } from "@/components/ui/spinner";
import { Check } from 'lucide-react';
export function Action43({ icon: Icon, busy = false, done = false, children, disabled, className = '', type = 'button', ...props }) {
    const Glyph = busy ? Spinner : done ? Check : Icon;
    return <Button {...props} type={type} className={'action43 ' + className} disabled={!!(disabled || busy)} aria-busy={busy || undefined}>
    {Glyph && <Glyph key={busy ? 'pending' : done ? 'done' : 'idle'} data-icon="inline-start" aria-hidden="true"/>}
    {children}
  </Button>;
}
