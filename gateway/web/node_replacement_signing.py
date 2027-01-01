"""Solicita firmas al Servidor fuera del bucle de radio del Gateway."""

from __future__ import annotations

import asyncio
import base64
import binascii
import time

from starlette.concurrency import run_in_threadpool

import cloud_runtime
from cloud_client import CloudError
import node_backup_api
import node_replacement_radio


MAX_REQUESTS = 8
RETRY_DELAY_S = 2
SIGNED_FRAME_BYTES = 179


def _sign_request(request, replacement):
    fields = dict(boot_id=request.boot_id, catalog_tag=request.catalog_tag.hex(), nonce=request.nonce.hex(),
                  permit_digest=request.permit_hash)
    if request.kind == 'relay_admission':
        route = 'relay-admission'
        fields['relay_device_uid'] = request.relay_device_uid
        fields['node_id'] = replacement.origin
    elif request.kind == 'welcome':
        route = 'welcome'
    else:
        raise ValueError('node_replacement_signature_kind_invalid')
    response = cloud_runtime.request('POST', f'node-replacement-tickets/operations/{request.operation_id}/{route}',
                                     actor=replacement.owner, body=fields, timeout=5)
    encoded = response.get('ticket') if isinstance(response, dict) else None
    if not isinstance(encoded, str) or len(encoded) != 4 * ((SIGNED_FRAME_BYTES + 2) // 3):
        raise CloudError('node_replacement_signature_response_invalid')
    try:
        ticket = base64.b64decode(encoded, validate=True)
    except binascii.Error:
        raise CloudError('node_replacement_signature_response_invalid') from None
    if len(ticket) != SIGNED_FRAME_BYTES:
        raise CloudError('node_replacement_signature_response_invalid')
    return ticket


def deliver_signatures():
    with node_backup_api.database() as conn:
        pending = node_replacement_radio.pending_signatures(conn, limit=MAX_REQUESTS)
        replacements = {operation: node_replacement_radio.signing_replacement(conn, operation)
                        for operation in {request.operation_id for request in pending}}
    completed = 0
    for request in pending:
        replacement = replacements[request.operation_id]
        if replacement is None:
            continue
        try:
            ticket = _sign_request(request, replacement)
        except CloudError:
            with node_backup_api.database(write=True) as conn:
                node_replacement_radio.defer_signature(conn, request, int(time.time()) + RETRY_DELAY_S)
            continue
        with node_backup_api.database(write=True) as conn:
            if node_replacement_radio.complete_signature(conn, request, ticket):
                completed += 1
    return completed


async def run_worker(ready):
    while True:
        interval = 1
        if ready():
            try:
                completed = await run_in_threadpool(deliver_signatures)
                if completed == MAX_REQUESTS:
                    interval = 0.1
            except node_backup_api.HTTPException:
                interval = RETRY_DELAY_S
        await asyncio.sleep(interval)
