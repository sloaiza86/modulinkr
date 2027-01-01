import { transferTitle } from '@/lib/node-operations';
import operations from '@/locales/node-operations.catalog';
import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { AlertDialog, AlertDialogFooter, AlertDialogContent, AlertDialogHeader, AlertDialogTitle, AlertDialogDescription } from "@/interface/controls/components/ui/alert-dialog.jsx";
import { Progress, ProgressValue } from "@/interface/controls/components/ui/progress.jsx";
import { Spinner } from "@/components/ui/spinner";
import firmwareCopy from "@/review/firmware-campaign-copy.catalog";
import copy from "@/review/admin-copy.catalog";
import { transferCopy as labels } from './transfer42.catalog.js';

function focusReopen(element) {
    if (!element) return;
    element.focus({ preventScroll: true });
    const bounds = element.getBoundingClientRect();
    if (bounds.top < 72 || bounds.bottom > window.innerHeight)
        element.scrollIntoView({ block: 'center', behavior: 'instant' });
}

export function ConfigurationTransfer({ progress, reading, local, cancelRead, onClose }) {
    const [closed, setClosed] = useState(false);
    const [cancelling, setCancelling] = useState(false);
    const wireless = progress.meshRead;
    const pending = wireless?.queued;
    async function cancel() {
        if (cancelling || !pending) return;
        setCancelling(true);
        try { await cancelRead(wireless.id); }
        finally { setCancelling(false); }
    }
    const title = local ? (reading ? labels.reading : labels.writing).replace('{channel}', labels.usb)
        : transferTitle(reading, progress.transport);
    const detail = !local && [operations.receiving, operations.transferring].includes(progress.description)
        ? '' : progress.description;
    if (closed) return <div className="transfer-summary42">
      <Progress aria-label={title} value={progress.value ?? null}>
        <div className="flex items-center justify-between w-full gap-2">
          <span>{[title, detail].filter(Boolean).join(' · ')}</span>
          {progress.value == null ? <Spinner aria-hidden="true"/> : <ProgressValue/>}
        </div>
      </Progress>
      <Button ref={focusReopen} type="button" variant="outline" size="sm" onClick={() => setClosed(false)}>
        {firmwareCopy.viewProgress}
      </Button>
    </div>;
    return <AlertDialog open onOpenChange={(_, details) => {
        if (!local) { if (onClose) onClose(); else setClosed(true); }
        else details.cancel();
    }}>
    <AlertDialogContent className="transfer42">
      <Progress className="fw41-operation" aria-label={title} value={progress.value ?? null}>
        <AlertDialogHeader aria-live="polite" aria-atomic="true">
          <div>
            <AlertDialogTitle>{title}</AlertDialogTitle>
            {progress.value == null ? <Spinner aria-label={copy.statuses.scenarios.loading}/> : <ProgressValue />}
          </div>
          <AlertDialogDescription>
            {detail}
            {!local && <span className="block">{reading ? operations.backgroundRead : operations.backgroundWrite}</span>}
          </AlertDialogDescription>
        </AlertDialogHeader>
      </Progress>
      {!local && <AlertDialogFooter>
        {pending ? <Button variant="outline" disabled={cancelling} onClick={cancel}>
          {cancelling && <Spinner/>}{copy.actions.cancel}
        </Button> : null}<Button variant="outline" onClick={() => onClose ? onClose() : setClosed(true)}>{copy.actions.close}</Button>
      </AlertDialogFooter>}
    </AlertDialogContent>
  </AlertDialog>;
}
