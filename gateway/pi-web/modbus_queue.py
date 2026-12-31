"""Se consulta la ocupación de un nodo dentro de la transacción que encola la operación."""


def has_pending_command(conn, origin, now):
    return conn.execute(
        """SELECT 1 FROM modbus_commands
           WHERE origin=? AND state IN ('queued','sent','accepted') AND expires+30>?""",
        (origin, now),
    ).fetchone() is not None


def has_pending_request(conn, origin, now):
    return conn.execute(
        """SELECT 1 FROM modbus_raw_requests
           WHERE origin=? AND state IN ('queued','sending','sent','accepted') AND expires+30>?""",
        (origin, now),
    ).fetchone() is not None
