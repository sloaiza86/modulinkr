#!/usr/bin/env python3
"""Encuadre serie de la radio LoRa y diagnóstico de sus tramas LoRa."""
from collections import deque
import json
import logging
import os
import re
import sys
import threading
import time

import serial

import protocol


SERIAL_LINE_MAX = 1024
SERIAL_READ_MAX = 4096
SERIAL_QUEUE_BLOCKS = 64
MAX_FRAME_BYTES = protocol.IDENTITY_OVERHEAD + protocol.IDENTITY_MAX_PAYLOAD
TX_LINE_OVERHEAD = len("TX ") + 16 + len(" \n")
RADIO_NOT_READY = -30002
OPERATION_ID = r"([0-9a-f]{16})"
RESULT_CODE = r"(-?[0-9]{1,5})"
RADIO_TX_RE = re.compile(
    rf"\[tx\] id={OPERATION_ID} len=([0-9]{{1,3}}) tx={RESULT_CODE} "
    rf"rx={RESULT_CODE} total=([0-9]{{1,10}})")
RADIO_PROFILE_RE = re.compile(
    rf"\[radio\] id={OPERATION_ID} net_id=([0-9]{{1,3}}) freq_hz=([0-9]{{1,9}}) "
    rf"sf=([0-9]{{1,2}}) bw_khz=([0-9]{{1,3}}) status={RESULT_CODE} rx={RESULT_CODE} valid=([01]) "
    r"tx_dbm=(0|[1-9][0-9]?) band=(HF|LF|NONE)")
RADIO_RX_STATE_RE = re.compile(rf"\[radio-rx\] status={RESULT_CODE}")
RADIO_RX_ERROR_RE = re.compile(
    rf"\[rx\] (?:CRC PHY mismatch|err code={RESULT_CODE}) \(errs=([0-9]{{1,10}})\)")
RX_RE = re.compile(
    r"\[rx\] #([0-9]{1,10}) len=([0-9]{1,3}) "
    r"rssi=(-?[0-9]{1,3}(?:\.[0-9]{1,3})?) snr=(-?[0-9]{1,3}(?:\.[0-9]{1,3})?) "
    r"hex=([0-9A-Fa-f]+)")


class SerialLineReader:
    def __init__(self):
        self.partial = bytearray()
        self.discarding = False

    def feed(self, chunk):
        remaining = chunk
        while remaining:
            fragment, separator, remaining = remaining.partition(b"\n")
            if not self.discarding:
                if len(self.partial) + len(fragment) <= SERIAL_LINE_MAX:
                    self.partial.extend(fragment)
                else:
                    self.partial.clear()
                    self.discarding = True
            if separator:
                raw = bytes(self.partial)
                self.partial.clear()
                self.discarding = False
                if raw:
                    try:
                        yield raw.removesuffix(b"\r").decode("utf-8")
                    except UnicodeDecodeError:
                        continue

    def read(self, connection):
        return self.feed(connection.read(min(connection.in_waiting or 1, SERIAL_READ_MAX)))


class SerialPortReader:
    """Lee un solo puerto y deja el encuadre y los acuses al hilo del servicio."""

    def __init__(self, connection):
        self._port = connection
        self._lines = SerialLineReader()
        self._blocks = deque()
        self._condition = threading.Condition()
        self._stopping = False
        self._error = None
        self._thread = threading.Thread(target=self._receive, name='radio-reader')
        self._thread.start()

    def _receive(self):
        try:
            while True:
                # Se espera antes de leer para no retirar del puerto un bloque sin espacio.
                with self._condition:
                    self._condition.wait_for(lambda: self._stopping or len(self._blocks) < SERIAL_QUEUE_BLOCKS)
                    if self._stopping:
                        return
                chunk = self._port.read(min(self._port.in_waiting or 1, SERIAL_READ_MAX))
                if chunk:
                    received_at = time.time()
                    with self._condition:
                        self._blocks.append((received_at, chunk))
                        self._condition.notify()
        except Exception as error:
            with self._condition:
                self._error = error
                self._condition.notify()

    def read(self, timeout):
        with self._condition:
            self._condition.wait_for(lambda: self._blocks or self._error or self._stopping, timeout)
            if not self._blocks:
                if self._error:
                    raise self._error
                return ()
            # El límite por turno se aplica a los bytes, aunque el puerto los entregue
            # en varios fragmentos. Se libera la cola antes de procesar las tramas.
            available = SERIAL_READ_MAX
            batch = []
            while self._blocks and len(self._blocks[0][1]) <= available:
                received_at, chunk = self._blocks.popleft()
                batch.append((received_at, chunk))
                available -= len(chunk)
            self._condition.notify()
        # Una línea partida toma la hora del bloque que contiene su salto de línea.
        return ((line, received_at) for received_at, chunk in batch for line in self._lines.feed(chunk))

    def close(self):
        with self._condition:
            self._stopping = True
            self._condition.notify_all()
        # El puerto permanece abierto hasta que termina la lectura con plazo de 50 ms.
        self._thread.join()
        if self._blocks or self._lines.partial:
            logging.getLogger('modulinkr.gateway').warning(
                'event=radio.reader_closed pending_bytes=%d partial_bytes=%d',
                sum(len(chunk) for _, chunk in self._blocks), len(self._lines.partial))
        self._blocks.clear()


def parse_rx(line):
    match = RX_RE.fullmatch(line)
    if not match:
        return None
    count, length, rssi, snr, payload = match.groups()
    size = int(length)
    if int(count) > 0xFFFFFFFF or not protocol.OVERHEAD <= size <= MAX_FRAME_BYTES or len(payload) != 2 * size:
        return None
    return bytes.fromhex(payload), float(rssi), float(snr)


def parse_frame(frame, key=None):
    return protocol.parse_frame(frame, key)


def main():
    port = sys.argv[1] if len(sys.argv) > 1 else '/dev/ttyUSB0'
    baud = int(sys.argv[2]) if len(sys.argv) > 2 else 115200
    key = None
    if os.environ.get('MODULINKR_SEC_ENABLED', '0') == '1':
        value = os.environ.get('MODULINKR_SEC_KEY', '')
        if len(value) != 32:
            raise SystemExit('Falta la clave de radio en el entorno operativo.')
        try:
            key = bytes.fromhex(value)
        except ValueError:
            raise SystemExit('La clave de radio del entorno no es hexadecimal.') from None
    print('Protocolo: 4.0 Puerto:', port, 'Baud:', baud)
    reader = SerialLineReader()
    with serial.Serial(port, baud, timeout=1) as connection:
        while True:
            for line in reader.read(connection):
                reception = parse_rx(line)
                if reception is None:
                    continue
                frame, rssi, snr = reception
                parsed = parse_frame(frame, key)
                fields = ('error', 'schema_str', 'frame_type_name', 'origin_id', 'dest_id', 'seq',
                          'device_uid', 'boot_id', 'catalog_tag', 'reads', 'st', 'ack_boot', 'ack_ts')
                result = {name: parsed[name] for name in fields if name in parsed}
                result.update(rssi=rssi, snr=snr)
                print(json.dumps(result, ensure_ascii=False, allow_nan=True), flush=True)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
