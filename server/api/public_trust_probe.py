"""Comprueba la raíz candidata por TLS mutuo antes de cambiar los servicios."""

from contextlib import suppress
from socketserver import BaseRequestHandler, TCPServer, ThreadingMixIn
import ssl
from threading import BoundedSemaphore, Thread
import time


HEAD = b'HEAD /modulinkr-tls-probe HTTP/1.1\r\n'
HTTP_RESULT = b'HTTP/1.1 204 No Content\r\nContent-Length: 0\r\nConnection: close\r\n\r\n'
MQTT_RESULT = b'\x20\x02\x00\x00'
TLS_HANDSHAKE_TIMEOUT = 20
CLIENT_REQUEST_TIMEOUT = 5


def response(stream):
    first = stream.read(1)
    if first == b'H' and first + stream.readline(128) == HEAD:
        return HTTP_RESULT
    if first != b'\x10':
        return None
    length = stream.read(1)
    if not length:
        return None
    size = length[0]
    if size & 128:
        high = stream.read(1)
        if not high or high[0] > 4:
            return None
        size = (size & 127) + high[0] * 128
    if not 12 <= size <= 640:
        return None
    packet = stream.read(size)
    if len(packet) != size or packet[:7] != b'\x00\x04MQTT\x04':
        return None
    return MQTT_RESULT


class ProbeHandler(BaseRequestHandler):
    def handle(self):
        server = self.server
        remaining = server.expires_at - time.time()
        if remaining <= 0:
            return
        try:
            self.request.settimeout(min(remaining, TLS_HANDSHAKE_TIMEOUT))
            with server.context.wrap_socket(self.request, server_side=True) as tls:
                peer = tls.getpeercert(binary_form=True)
                remaining = server.expires_at - time.time()
                if not peer or remaining <= 0:
                    return
                tls.settimeout(min(remaining, CLIENT_REQUEST_TIMEOUT))
                with tls.makefile('rb') as stream:
                    reply = response(stream)
                if reply and time.time() < server.expires_at:
                    accepted = server.observe(server.request_id, ssl.DER_cert_to_PEM_cert(peer))
                    if accepted:
                        tls.sendall(reply)
        except (OSError, ValueError):
            pass


class ProbeServer(ThreadingMixIn, TCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 16

    def __init__(self, address, context, request_id, expires_at, observe):
        self.context = context
        self.request_id = request_id
        self.expires_at = expires_at
        self.observe = observe
        self.slots = BoundedSemaphore(8)
        super().__init__(address, ProbeHandler)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


class PublicTrustProbe:
    def __init__(self, address, certificate, key, client_ca, request_id, expires_at, observe):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_cert_chain(certificate, key)
        context.load_verify_locations(cafile=str(client_ca))
        self.listener = ProbeServer(address, context, request_id, expires_at, observe)
        self.thread = Thread(target=self.run, name='public-tls-probe', daemon=True)
        try:
            self.thread.start()
        except RuntimeError:
            self.listener.server_close()
            raise

    def run(self):
        self.listener.timeout = 0.25
        try:
            while time.time() < self.listener.expires_at:
                self.listener.handle_request()
        finally:
            self.listener.server_close()

    def close(self):
        self.listener.expires_at = 0
        self.thread.join(1)
        with suppress(OSError):
            self.listener.server_close()
