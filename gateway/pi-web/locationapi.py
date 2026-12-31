"""Consulta local de ubicaciones sin dependencia del servidor remoto."""
from contextlib import closing
import sqlite3
import sys
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
import netstatus

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'pi-service'))
import node_locations

router = APIRouter(prefix='/api/locations')


@router.get('')
def node_positions():
    try:
        with closing(sqlite3.connect(Path(netstatus.DB_PATH).resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn, conn:
            return node_locations.locations_sqlite(conn, time.time())
    except (sqlite3.Error, ValueError):
        raise HTTPException(503, {'code': 'locations_unavailable'}) from None
