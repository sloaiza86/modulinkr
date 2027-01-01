import { browserSerial } from '@/lib/atom-usb-ports';
import u from '@/review/updates-copy.catalog';
import { Badge } from '@/components/ui/badge';
import { useOperationAccess } from '@/hooks/use-operation-access';
import { versionWithoutBuild } from "@/lib/firmware-version.ts";
import { ControlDescription } from "@/interface/controls/components/network/control-description.jsx";
import { TriangleAlertIcon, Usb, Download, CircleAlert, Info, MonitorCheck } from 'lucide-react';
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Tabs, TabsTrigger, TabsContent } from "@/interface/controls/components/ui/tabs.jsx";
import { AdminFacts, AdminSection } from "@/interface/controls/review/admin-primitives.jsx";
import { SettingsCategoryList } from "@/interface/controls/review/settings-category-list.jsx";
import { FirmwareCampaign } from "@/interface/settings/Firmware39Campaign.jsx";
import { FirmwareAttemptHistory } from "@/interface/settings/Firmware39Attempts.jsx";
import campaignCopy from "@/review/firmware-campaign-copy.catalog";
import { string, record } from "@/lib/settings-api";
import copy from "@/review/admin-copy.catalog";
import firmwareCopy from "@/review/firmware-copy.catalog.ts";
export function FirmwareUpdate({ values, set, nodes, current, usb, usbIdentity, available, notes, onIdentifyUsb, onInstallUsb, onPrepareRak, onInstall, onAction, onCampaignSaved }) {
    const { read } = useOperationAccess();
    const target = read ? String(values['firmware-target']) : 'usb';
    const supported = !!browserSerial()?.getPorts;
    const rak = record(usbIdentity?.rak);
    const attempt = string(values['firmware-attempt-id']);
    const rakNeedsAttention = usb && rak.approved === false;
    const rakPreparationAvailable = usb && rak.can_prepare === true;
    const showRakAction = rakNeedsAttention || rakPreparationAvailable;
    const matches = (installed, offered) => typeof installed === 'string' && installed.length > 0 && installed === offered;
    const version = (value) => versionWithoutBuild(string(value, copy.unknown));
    const releaseNotes = (_availableVersion) => <ControlDescription label={firmwareCopy.viewChanges} description={notes}/>;
    const rakWarning = rakNeedsAttention ? <Alert>
    <TriangleAlertIcon aria-hidden="true" className="text-status-warning"/>
    <AlertTitle>{firmwareCopy.rakAlert}</AlertTitle>
    <AlertDescription>{string(rak.reason)}</AlertDescription>
  </Alert> : null;
    return <Tabs value={target} onValueChange={value => { if (value) {
        set('firmware-target', String(value));
    } }} className="gap-6">
    <SettingsCategoryList aria-label={copy.firmware.channel}>{read && <TabsTrigger value="mesh" className="flex-none px-3">{campaignCopy.title}</TabsTrigger>}<TabsTrigger value="usb" className="flex-none px-3">{copy.firmware.usbTab}</TabsTrigger></SettingsCategoryList>
    <TabsContent value={target} className="flex min-w-0 flex-col gap-6">
      {target === 'usb' ? <div className="fw39-usb">
        <AdminSection title={!supported ? u.usbConnection : usb ? u.connectedNode : u.connect}>
          {!supported ? <Alert className="usbNotice"><Info aria-hidden="true"/>
            <AlertDescription>{u.unsupported}{read && ' ' + u.useNetwork.replace('{network}', campaignCopy.title)}</AlertDescription>
          </Alert> : <div className="updateUsb">
            {!usb ? <p>{u.requirements}</p> : <div>
              <div className="updateLine">
                <strong>{string(usbIdentity.name ?? usbIdentity.node_name, usbIdentity.configured === false ? firmwareCopy.unconfigured : firmwareCopy.unnamed)}</strong>
                {usbIdentity.device_uid && <Badge variant="success" wrap>{u.verified}</Badge>}
              </div>
              {usbIdentity.device_uid && <p>{usbIdentity.device_uid}</p>}
              <AdminFacts valueAnnotations={{ [copy.firmware.available]: notes ? releaseNotes(available) : null }} rows={[
                  [copy.firmware.installed, version(usbIdentity.version)],
                  [copy.firmware.available, available ? version(available) : campaignCopy.errors.campaign_image_unavailable],
                  [u.nodeRadio, string(rak.version, copy.unknown) + (rak.approved === true ? ' · ' + u.compatible : '')],
              ]}/>
              {rakWarning}
            </div>}
            <Alert className="usbNotice"><CircleAlert aria-hidden="true"/>
              <AlertDescription>{usb ? u.duringUsb : u.beforeUsb}</AlertDescription>
            </Alert>
            <div className="updateLine usbActions">
              <Button variant={usb ? 'outline' : 'default'} disabled={!current} onClick={onIdentifyUsb}>
                <Usb data-icon="inline-start" aria-hidden="true"/>{usb ? u.changeNode : u.selectUsb}
              </Button>
              {showRakAction && <Button variant="outline" disabled={!current || !rakPreparationAvailable} onClick={onPrepareRak}><Download data-icon="inline-start" aria-hidden="true"/>{firmwareCopy.updateRak}</Button>}
              {usb && <Button disabled={!current || !available || rak.approved !== true || matches(usbIdentity.version, available)} onClick={onInstallUsb}><MonitorCheck data-icon="inline-start" aria-hidden="true"/>{firmwareCopy.start}</Button>}
            </div>
          </div>}
        </AdminSection>
        {read && <FirmwareAttemptHistory channel="usb" selected={attempt}/>}
      </div> : <FirmwareCampaign parentBusy={!current} values={values} set={set} onSaved={onCampaignSaved} legacyNodes={nodes} onAction={onAction} onInstall={onInstall}/>}
    </TabsContent>
  </Tabs>;
}
