#!/usr/bin/env python3
"""ModuLinkr, persistencia del histórico de salud de radio.

Implementa db-schema.md §6: procesa los mensajes que el gateway publica en
`modulinkr/v2/{deployment_id}/{node_id}/health` a partir de la trama NODE_HEALTH
(frame-format.md §16) y los guarda en la tabla `node_health`.

Un nodo que se recupera solo borra la prueba de que algo iba mal. Sin este
histórico, el único rastro de un fallo de radio vive en el log del Pi, que
rota, y en el broker, que no retiene estos mensajes.

Deduplicación: el nodo emite la misma trama tres veces espaciadas un minuto
para sobrevivir a un enlace degradado (§16.2). Las tres copias describen el
mismo evento. Se comparan los contadores dentro de la misma asignación,
identidad física y sesión del nodo.
"""

from __future__ import annotations

import logging

import identity_ingest

LOG = logging.getLogger("modulinkr.health")

SCHEMA_MAJOR = "4"

# Motivos válidos de fallo (frame-format.md §16.1). Un valor fuera de la
# lista no invalida el mensaje: se guarda tal cual y queda visible en la
# consulta, porque perder el evento sería peor que guardarlo con una
# etiqueta desconocida.
KNOWN_FAULTS = ("ninguno", "transmisor mudo", "receptor mudo")


def _counter(value, default: int = 0) -> int:
    """Entero no negativo, o el valor por defecto. Los contadores llegan del
    firmware como uint16 o uint32; un tipo raro no debe tumbar la ingesta."""
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return value if value >= 0 else default


def process_health(db, topic_id: int, payload: dict, stats: dict) -> None:
    """Procesa un mensaje de salud. Los malformados se descartan con log."""

    schema = str(payload.get("schema_version", ""))
    if not schema.startswith(SCHEMA_MAJOR + "."):
        stats["hlt_bad"] += 1
        LOG.warning("event=health.rejected reason=unsupported_schema schema_version=%r", schema)
        return

    node_id = payload.get("node_id")
    if type(node_id) is not int or not 1 <= node_id <= 254:
        stats["hlt_bad"] += 1
        LOG.warning("event=health.rejected reason=invalid_node_id node_id=%r", node_id)
        return
    if node_id != topic_id:
        # Una discrepancia de origen no puede atribuirse a otro equipo.
        LOG.warning("event=health.rejected reason=topic_node_mismatch node_id=%d topic_node_id=%d",
                    node_id, topic_id)
        stats['hlt_bad']+=1
        return

    uid, boot = payload.get('device_uid'), payload.get('boot_id')
    assignment = payload.get('assignment_id')
    if (not identity_ingest.valid_uid(uid) or type(boot) is not int or not 1 <= boot <= 0xffffffff
            or assignment is not None and (not isinstance(assignment, str)
                                            or not identity_ingest.OPERATION_ID.fullmatch(assignment))):
        stats['hlt_bad'] += 1
        LOG.warning('event=health.rejected reason=invalid_identity origin=%d', node_id)
        return
    fault = payload.get("fault")
    if fault is not None and (not isinstance(fault, str) or (fault and not fault.isprintable())):
        stats["hlt_bad"] += 1
        LOG.warning("event=health.rejected reason=invalid_fault origin=%d", node_id)
        return
    fault = fault or "desconocido"
    if fault not in KNOWN_FAULTS:
        LOG.warning("event=health.unknown_fault origin=%d", node_id)

    recoveries = payload.get("recoveries")
    radio = payload.get("radio")
    if ((recoveries is not None and not isinstance(recoveries, dict)) or
            (radio is not None and not isinstance(radio, dict))):
        stats["hlt_bad"] += 1
        LOG.warning("event=health.rejected reason=invalid_counters origin=%d", node_id)
        return
    recoveries = recoveries or {}
    radio = radio or {}
    reset_reason = _counter(payload.get("reset_reason"))
    boots = _counter(payload.get("boots"))
    recovery_counts = tuple(_counter(recoveries.get(key)) for key in ("probe", "reinit", "reset", "reboot"))
    radio_counts = tuple(_counter(radio.get(key)) for key in ("tx_psend", "tx_done", "rx_valid"))
    if reset_reason > 0x7FFF or max(boots, *recovery_counts) > 0x7FFFFFFF or max(radio_counts) > 0x7FFFFFFFFFFFFFFF:
        stats["hlt_bad"] += 1
        LOG.warning("event=health.rejected reason=counter_out_of_range origin=%d", node_id)
        return

    conn = identity_ingest.scoped(db, payload["deployment_id"])
    with conn.cursor() as cur:
        # El nodo puede no estar dado de alta si su register aún no llegó: se
        # crea con un nombre provisional que el register posterior corrige,
        # porque la clave foránea lo exige y perder el evento sería peor.
        cur.execute(
            """INSERT INTO nodes (node_id, name) VALUES (%s, %s)
               ON CONFLICT (node_id) DO NOTHING""",
            (node_id, f"node-{node_id}"))

        cur.execute(
            """INSERT INTO node_health
                   (node_id, fault, reset_reason, boots,
                    probes, reinits, resets, reboots,
                    tx_psend, tx_done, rx_valid, device_uid, boot_id, assignment_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT DO NOTHING""",
            (node_id, fault, reset_reason, boots, *recovery_counts, *radio_counts, uid, boot, assignment))
        inserted = cur.rowcount == 1

    conn.commit()

    if inserted:
        stats["hlt_ok"] += 1
        LOG.info("event=health.stored origin=%d fault=%s boots=%d l1=%d l2=%d l3=%d l4=%d",
                 node_id, fault, boots, *recovery_counts)
    else:
        stats["hlt_dup"] += 1
