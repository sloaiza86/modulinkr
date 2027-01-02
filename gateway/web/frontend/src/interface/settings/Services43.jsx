import { LoadingPanel } from '@/components/ui/workspace-loading'
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { useOperationAccess } from '@/hooks/use-operation-access';
import { useCurrentNetwork } from '@/interface/session';
import { SettingsNotice } from './Work52';
import { useEffect, useState } from 'react';
import { readServerAddress } from '@/lib/server-address';
import { Server43, Link43 } from "@/interface/settings/serviceLinks43.jsx";
import { Proxy43 } from "@/interface/settings/serviceProxy43.jsx";
import { Mail43 } from "@/interface/settings/serviceMail43.jsx";

function useServerAddress(enabled) {
  const [result, setResult] = useState(null)
  const [revision, retry] = useState(0)
  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    readServerAddress(controller.signal).then(result => {
      if (!controller.signal.aborted) setResult(result)
    }).catch(() => {
      if (!controller.signal.aborted) setResult({ error: 'server_address_unavailable' })
    })
    return () => controller.abort()
  }, [enabled, revision])
  return {
    ...result, loading: !result, legacy: result?.error === 'server_address_unsupported',
    setResult, refresh() { setResult(null); retry(value => value + 1) },
  }
}

export function Services43(p) {
    const { kind } = p;
    const smtp = kind === 'smtp', proxy = kind === 'proxy';
    const address = useServerAddress(['server', 'mqtt', 'database'].includes(kind));
    const settings = useGatewayResource(smtp ? '/api/smtp' : null);
    const mqtt = useGatewayResource(kind === 'mqtt' || kind === 'server' ? '/api/mqtt/estado' : null, 5000, undefined, { visibleOnly: true });
    const database = useGatewayResource(kind === 'database' || kind === 'server' ? '/api/cloud/connection' : null, 10000, undefined, { visibleOnly: true });
    const network = useCurrentNetwork();
    const { read } = useOperationAccess();
    const fallback = read && (kind === 'database' || kind === 'server') && (network.stale || (!network.ready && network.error));
    const status = useGatewayResource(fallback ? '/api/sistema/estado' : null, 5000, undefined, { visibleOnly: true });
    const system = fallback ? status : { data: network.observation, error: network.stale, refresh: network.refreshSystemStatus };
    if (proxy) return <Proxy43 {...p} initial={p.proxy.data} refresh={p.proxy.refresh}/>;
    const required = kind === 'server' ? [mqtt, database] : [smtp ? settings : kind === 'mqtt' ? mqtt : database];
    const missing = required.find(resource => !resource.data);
    if (missing) return missing.loading ? <LoadingPanel /> : <SettingsNotice kind={kind} state={missing}/>;
    if (smtp) return <Mail43 {...p} initial={settings.data}/>;
    const sources = { mqtt, database, system, address };
    return kind === 'server' ? <Server43 {...p} sources={sources}/> : <Link43 key={kind} {...p} sources={sources}/>;
}
