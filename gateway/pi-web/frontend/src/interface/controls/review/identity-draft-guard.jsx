import { useIdentityConnection } from "@/review/identity-connection.tsx";
import { useEffect, useImperativeHandle, useRef, useState } from 'react';
import { Button } from "@/components/ui/button.tsx";
import { AlertDialog, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/interface/controls/components/ui/alert-dialog.jsx";
import copy from "@/review/users-copy.catalog.ts";
export function useIdentityDraftGuard(dirty, navigationRef, discard) {
    const remote = useIdentityConnection();
    const [open, setOpen] = useState(false);
    const pending = useRef(null);
    const origin = useRef(null);
    const requestLeave = (proceed) => {
        if (remote?.busy)
            return;
        if (!dirty) {
            proceed();
            return;
        }
        origin.current = document.activeElement;
        pending.current = proceed;
        setOpen(true);
    };
    useImperativeHandle(navigationRef, () => ({ requestLeave }));
    useEffect(() => {
        if (!dirty)
            return;
        const protect = (event) => { event.preventDefault(); event.returnValue = ''; };
        window.addEventListener('beforeunload', protect);
        return () => window.removeEventListener('beforeunload', protect);
    }, [dirty]);
    const dialog = <AlertDialog open={open} onOpenChange={setOpen}><AlertDialogContent finalFocus={() => origin.current?.isConnected ? origin.current : false}><AlertDialogHeader><AlertDialogTitle>{copy.discardTitle}</AlertDialogTitle><AlertDialogDescription>{copy.discardHelp}</AlertDialogDescription></AlertDialogHeader><AlertDialogFooter><Button variant="outline" onClick={() => { setOpen(false); pending.current = null; }}>{copy.cancel}</Button><Button variant="destructive" onClick={() => { const proceed = pending.current; pending.current = null; setOpen(false); discard(); proceed?.(); }}>{copy.discard}</Button></AlertDialogFooter></AlertDialogContent></AlertDialog>;
    return { requestLeave, dialog };
}
