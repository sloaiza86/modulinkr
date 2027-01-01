"""Reserva y verifica las sesiones de LoRa con la autoridad vigente."""

import asyncio
import logging
from pathlib import Path

from starlette.concurrency import run_in_threadpool

from cloud_client import CloudError, GATEWAY_RADIO_SESSIONS_PATH
import cloud_runtime
from gateway_radio_sessions import RadioSessionLedger
from gateway_replacement_access import reserve_restored_gateway_sessions
import netstatus
import setup_state


LOG = logging.getLogger('modulinkr.gateway_radio_sessions')
REFRESH_SECONDS = 30
RESPONSE_FIELDS = {'deployment_id', 'device_uid', 'installation_id', 'request_id', 'first_boot', 'last_boot'}


def _adopt(ledger, reply, request, deployment, gateway):
    if (not isinstance(reply, dict) or reply.keys() != RESPONSE_FIELDS
            or (reply['deployment_id'], reply['device_uid']) != (deployment, gateway)
            or (reply['installation_id'], reply['request_id']) != (request['installation_id'], request['request_id'])
            or type(reply['first_boot']) is not int or type(reply['last_boot']) is not int
            or not request['minimum_boot'] < reply['first_boot'] <= reply['last_boot'] <= 0xFFFFFFFF):
        raise ValueError('gateway_radio_sessions_response_invalid')
    ledger.accept_reservation(reply)


def replenishment():
    with setup_state.runtime_write_access() as allowed:
        if not allowed:
            return False
        configuration = cloud_runtime.settings()
        gateway = cloud_runtime.gateway_uid()
        deployment = configuration.deployment_id or gateway
        connection_id = cloud_runtime.connection_id(configuration)
        ledger = RadioSessionLedger(Path(netstatus.DB_PATH))
        request = ledger.prepare_request(gateway)
        if request is None:
            return False
        with cloud_runtime.lease(configuration) as client:
            reply = client.request('POST', GATEWAY_RADIO_SESSIONS_PATH, body=request, timeout=5)
        if (cloud_runtime.settings(), cloud_runtime.gateway_uid(), cloud_runtime.connection_id()) != (
                configuration, gateway, connection_id):
            raise ValueError('gateway_radio_sessions_identity_changed')
        _adopt(ledger, reply, request, deployment, gateway)
        return True


def reserve_for_restore(remote, mode, database, *, deployment, gateway, operation, validate):
    ledger = RadioSessionLedger(database)
    request = ledger.prepare_request(gateway, restore=True, restoration_id=operation)
    if request is None:
        if ledger.has_reservation(gateway):
            return
        raise ValueError('gateway_radio_sessions_continuity_required')
    validate()
    reply = reserve_restored_gateway_sessions(remote, mode, deployment, gateway, request)
    validate()
    _adopt(ledger, reply, request, deployment, gateway)


async def run_worker(ready):
    failed = False
    while True:
        if ready():
            try:
                await run_in_threadpool(replenishment)
            except (CloudError, OSError, ValueError):
                if not failed:
                    LOG.warning('event=gateway_radio_sessions.reservation_unavailable')
                failed = True
            else:
                failed = False
        await asyncio.sleep(REFRESH_SECONDS)
