"""Ejecuta el visor con recarga TLS y renovación automática en Compose."""

import asyncio
import logging
import os
from pathlib import Path
import ssl
import time

import uvicorn

from cloud_client import CloudError
import cloud_runtime
import viewer_renewal


LOG = logging.getLogger('modulinkr.viewer_tls')


def renew_viewer_certificate():
    try:
        site = viewer_renewal.configuration()
        if site is not None:
            result = viewer_renewal.renew(site, cloud_runtime.settings(), cloud_runtime.gateway_uid(), restart=lambda: None)
            if result['state'] == 'rolled_back':
                LOG.error('event=viewer_tls.renewal_rolled_back')
    except (OSError, ValueError, CloudError):
        LOG.error('event=viewer_tls.renewal_failed')


def recover_viewer_activation():
    try:
        site = viewer_renewal.activation_site()
        if site is not None:
            viewer_renewal.recover_manual_activation(site)
    except (OSError, ValueError, KeyError):
        LOG.error('event=viewer_tls.activation_recovery_failed')


class ViewerServer(uvicorn.Server):
    def __init__(self, config):
        super().__init__(config)
        self.paths = (Path(config.ssl_certfile), Path(config.ssl_keyfile))
        self.signature = self.certificate_signature()
        self.in_container = os.environ.get('MODULINKR_SETUP_PLATFORM') == 'container'
        self.next_renewal = 0
        self.renewal = None
        self.recovery = None
        viewer_renewal.enable_live_reload(config.port)

    def certificate_signature(self):
        details = [path.stat() for path in self.paths]
        return tuple((info.st_ino, info.st_mtime_ns) for info in details)

    async def on_tick(self, counter):
        if counter % 10 == 0:
            try:
                signature = self.certificate_signature()
                if signature != self.signature:
                    candidate = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    candidate.load_cert_chain(*self.paths)
                    self.config.ssl.load_cert_chain(*self.paths)
                    self.signature = signature
            except (OSError, ValueError):
                LOG.error('event=viewer_tls.reload_failed')
            manual_trial = viewer_renewal.viewer.DIRECTORY / 'renewal' / 'manual-trial'
            if manual_trial.exists() and (self.recovery is None or self.recovery.done()):
                self.recovery = asyncio.create_task(asyncio.to_thread(recover_viewer_activation))
            identity_path = os.environ.get('MODULINKR_IDENTITY_CONFIG')
            if self.in_container and time.monotonic() >= self.next_renewal and identity_path and Path(identity_path).is_file():
                self.next_renewal = time.monotonic() + 3600
                self.renewal = asyncio.create_task(asyncio.to_thread(renew_viewer_certificate))
        return await super().on_tick(counter)


def main():
    port = 8443 if os.environ.get('MODULINKR_SETUP_PLATFORM') == 'container' else int(os.environ.get('MODULINKR_WEB_PORT', '443'))
    config = uvicorn.Config('web_service:app', host='0.0.0.0', port=port, proxy_headers=False,
                            ssl_certfile=os.environ['MODULINKR_WEB_CERT'], ssl_keyfile=os.environ['MODULINKR_WEB_KEY'])
    ViewerServer(config).run()


if __name__ == '__main__':
    main()
