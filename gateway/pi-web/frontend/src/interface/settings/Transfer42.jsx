import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { AlertDialog, AlertDialogFooter, AlertDialogContent, AlertDialogHeader, AlertDialogTitle, AlertDialogDescription } from "@/interface/controls/components/ui/alert-dialog.jsx";
import { Progress, ProgressValue } from "@/interface/controls/components/ui/progress.jsx";
import { Spinner } from "@/components/ui/spinner";
import firmwareCopy from "@/review/firmware-campaign-copy.catalog";
import copy from "@/review/admin-copy.catalog";
import { transferCopy as labels } from './transfer42.catalog.js';

function focusReopen(element) {
    element?.focus({ preventScroll: true });
}

export function ConfigurationTransfer({ progress, reading, local, cancelRead }) {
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
    const title = (reading ? labels.reading : labels.writing).replace('{channel}', local ? labels.usb : labels.mesh);
    if (closed) return <div className="transfer-summary42">
      <Progress aria-label={title} value={progress.value ?? null}>
        <div className="flex items-center justify-between w-full gap-2">
          <span>{progress.description}</span>
          {progress.value == null ? <Spinner aria-hidden="true"/> : <ProgressValue/>}
        </div>
      </Progress>
      <Button ref={focusReopen} type="button" variant="outline" size="sm" onClick={() => setClosed(false)}>
        {firmwareCopy.viewProgress}
      </Button>
    </div>;
    return <AlertDialog open onOpenChange={(_, details) => {
        if (wireless && !pending) setClosed(true);
        else details.cancel();
    }}>
    <AlertDialogContent className="transfer42">
      <Progress className="fw41-operation" aria-label={copy.configurationRead.progressLabel} value={progress.value ?? null}>
        <AlertDialogHeader aria-live="polite" aria-atomic="true">
          <div>
            <AlertDialogTitle>{title}</AlertDialogTitle>
            {progress.value == null ? <Spinner aria-label={copy.statuses.scenarios.loading}/> : <ProgressValue />}
          </div>
          <AlertDialogDescription>
            {progress.description}
            {wireless && !pending && <span className="block">{copy.configurationRead.continueInBackground}</span>}
          </AlertDialogDescription>
        </AlertDialogHeader>
      </Progress>
      {wireless && <AlertDialogFooter>
        {pending ? <Button variant="outline" disabled={cancelling} onClick={cancel}>
          {cancelling && <Spinner/>}{copy.actions.cancel}
        </Button> : <Button variant="outline" onClick={() => setClosed(true)}>{copy.actions.close}</Button>}
      </AlertDialogFooter>}
    </AlertDialogContent>
  </AlertDialog>;
}
