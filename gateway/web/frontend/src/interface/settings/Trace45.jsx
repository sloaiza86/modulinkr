import { useState } from 'react';
import { Card } from "@/components/ui/card.tsx";
import { Tabs, TabsContent, TabsTrigger } from "@/interface/controls/components/ui/tabs.jsx";
import { SettingsCategoryList } from "@/interface/controls/review/settings-category-list.jsx";
import copy from "@/review/admin-copy.catalog";
import settings from "@/review/admin-fields.catalog";
import { TraceSource45 } from "@/interface/settings/trace45Panel.jsx";
import { useTrace45 } from "@/interface/settings/use-trace.js";
import { Archive45 } from "@/interface/settings/trace45Archive.jsx";
import { workspaceTab } from '@/lib/help-destinations';
export function Trace45({ kind }) {
    const logs = kind === 'logs', labels = copy.logsViews;
    const [tab, select] = useState(() => logs ? (workspaceTab('logs') === 'diagnostic' ? 'diagnostic' : 'network') : (workspaceTab('diagnostic') === 'usb' ? 'usb' : 'gateway'));
    const model = useTrace45();
    return <Card className="trace45">
  <Tabs value={tab} onValueChange={v => v && select(v)}>
   <div className="tabs44-head">
    <SettingsCategoryList aria-label={logs ? labels.label : copy.diagnostic.sections}>
     {logs ? <><TabsTrigger value="network">{labels.network}</TabsTrigger><TabsTrigger value="diagnostic" aria-label={labels.diagnostic}><span className="short45">{labels.shortDiagnostic}</span><span className="wide45">{labels.diagnostic}</span></TabsTrigger></> :
            settings.fields['diagnostic-source'].options.map(o => <TabsTrigger value={o.value} key={o.value}>{o.label}</TabsTrigger>)}
    </SettingsCategoryList>
   </div>
   <TabsContent value={tab} className="traceBody45">
    {logs ? <Archive45 view={tab}/> : <TraceSource45 model={model} source={tab}/>}
   </TabsContent>
  </Tabs>
 </Card>;
}
