"""Receptor SMTP local con certificados efímeros para la prueba de integración."""
import base64
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
import os
import secrets
import socketserver
import ssl
import threading
from types import SimpleNamespace

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec


def tls_server(directory):
    ca_key = ec.generate_private_key(ec.SECP256R1())
    server_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'SMTP fixture CA')])
    server_name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'SMTP fixture')])
    now = datetime.now(timezone.utc)

    def certificate(subject, public_key):
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(ca_name).public_key(public_key)
                .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(hours=1))
                .not_valid_after(now + timedelta(days=1)))

    root = (certificate(ca_name, ca_key.public_key()).add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
            .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)
            .sign(ca_key, hashes.SHA256()))
    leaf = (certificate(server_name, server_key.public_key())
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address('127.0.0.1'))]), False)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .sign(ca_key, hashes.SHA256()))
    root_path, leaf_path, key_path = (directory / name for name in ('smtp-root.pem', 'smtp-leaf.pem', 'smtp-key.pem'))
    root_path.write_bytes(root.public_bytes(serialization.Encoding.PEM))
    leaf_path.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    descriptor = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'wb') as handle:
        handle.write(server_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(leaf_path, key_path)
    return context, root_path


@contextmanager
def smtp_sink(directory, security='starttls', *, reject_recipient=False, reject_data=False, require_auth=True,
              disconnect_after_data=False):
    context, root = tls_server(directory)
    sink = SimpleNamespace(hostname='127.0.0.1', root_certificate=root, username='fixture-user',
                           password=secrets.token_urlsafe(16), messages=[], authenticated=[])

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            connection = self.request
            connection.settimeout(3)
            reader = None
            secured = security == 'tls'
            authenticated = False
            sender = recipient = None
            try:
                if secured:
                    connection = context.wrap_socket(connection, server_side=True)
                reader = connection.makefile('rb')
                connection.sendall(b'220 fixture.local ready\r\n')
                while line := reader.readline(4096):
                    command, _, argument = line.strip().partition(b' ')
                    match command.upper():
                        case b'EHLO':
                            if secured:
                                reply = b'250-fixture.local\r\n250 AUTH PLAIN\r\n'
                            else:
                                reply = b'250-fixture.local\r\n250 STARTTLS\r\n'
                        case b'STARTTLS' if not secured:
                            connection.sendall(b'220 Ready for TLS\r\n')
                            reader.close()
                            connection = context.wrap_socket(connection, server_side=True)
                            reader = connection.makefile('rb')
                            secured = True
                            continue
                        case b'AUTH':
                            mechanism, _, challenge = argument.partition(b' ')
                            expected = b'\x00' + sink.username.encode() + b'\x00' + sink.password.encode()
                            authenticated = secured and mechanism == b'PLAIN' and base64.b64decode(challenge) == expected
                            sink.authenticated.append(authenticated)
                            reply = b'235 Authentication successful\r\n' if authenticated else b'535 Credentials rejected\r\n'
                        case b'MAIL':
                            sender = argument.removeprefix(b'FROM:').strip(b'<>').decode()
                            reply = b'250 Sender accepted\r\n' if secured and (authenticated or not require_auth) else b'530 Authentication required\r\n'
                        case b'RCPT':
                            recipient = argument.removeprefix(b'TO:').strip(b'<>').decode()
                            reply = b'550 Recipient rejected\r\n' if reject_recipient else b'250 Recipient accepted\r\n'
                        case b'DATA':
                            if reject_data:
                                connection.sendall(b'554 Message rejected\r\n')
                                continue
                            connection.sendall(b'354 End with dot\r\n')
                            content = bytearray()
                            while (part := reader.readline(4096)) and part != b'.\r\n':
                                content.extend(part[1:] if part.startswith(b'..') else part)
                            if not part:
                                return
                            sink.messages.append(dict(sender=sender, recipient=recipient, data=bytes(content),
                                                      secured=secured, authenticated=authenticated))
                            if disconnect_after_data:
                                return
                            reply = b'250 Queued\r\n'
                        case b'QUIT':
                            connection.sendall(b'221 Bye\r\n')
                            return
                        case _:
                            reply = b'500 Unknown command\r\n'
                    connection.sendall(reply)
            except OSError:
                pass
            finally:
                if reader is not None:
                    reader.close()
                connection.close()

    class Server(socketserver.ThreadingTCPServer):
        daemon_threads = True

    with Server((sink.hostname, 0), Handler) as server:
        sink.port = server.server_address[1]
        worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        worker.start()
        try:
            yield sink
        finally:
            server.shutdown()
            worker.join()
