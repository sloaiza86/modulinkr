"""Publica la confianza del broker después de verificar su cadena y su nombre."""
import argparse
import ipaddress
import json
from pathlib import Path
import re
import ssl
import subprocess

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

from .mqtt_policy import atomic_public


def endpoint_metadata(host, port, certificate, ca_file=None):
    if not re.fullmatch('[A-Za-z0-9.:-]{1,253}', host) or type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('mqtt_endpoint_invalid')
    certificate = Path(certificate)
    if certificate.stat().st_size > 65536:
        raise ValueError('mqtt_server_chain_invalid')
    chain = x509.load_pem_x509_certificates(certificate.read_bytes())
    if not chain:
        raise ValueError('mqtt_server_chain_invalid')
    context = ssl.create_default_context(cafile=str(ca_file) if ca_file else None)
    roots = [x509.load_der_x509_certificate(item) for item in context.get_ca_certs(binary_form=True)]
    command = ['openssl', 'verify', '-purpose', 'sslserver', '-untrusted', str(certificate)]
    if ca_file:
        command += ['-CAfile', str(ca_file)]
    try:
        ipaddress.ip_address(host)
        command += ['-verify_ip', host]
    except ValueError:
        command += ['-verify_hostname', host]
    result = subprocess.run(command + [str(certificate)], capture_output=True, timeout=10, check=False)
    if result.returncode:
        raise ValueError('mqtt_server_identity_invalid')
    trusted = {item.fingerprint(hashes.SHA256()): item for item in roots}
    current = chain[0]
    visited = set()
    for _ in range(10):
        fingerprint = current.fingerprint(hashes.SHA256())
        if fingerprint in trusted:
            return {'host': host, 'port': port,
                    'server_ca': trusted[fingerprint].public_bytes(serialization.Encoding.PEM).decode()}
        if fingerprint in visited:
            break
        visited.add(fingerprint)
        for parent in chain[1:] + roots:
            try:
                current.verify_directly_issued_by(parent)
            except (ValueError, TypeError):
                continue
            current = parent
            break
        else:
            break
    raise ValueError('mqtt_server_trust_anchor_unavailable')


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', required=True)
    parser.add_argument('--port', type=int, default=8883)
    parser.add_argument('--certificate', required=True)
    parser.add_argument('--ca-file')
    parser.add_argument('--output', default='/etc/modulinkr/mqtt-endpoint.json')
    args = parser.parse_args(argv)
    try:
        value = endpoint_metadata(args.host, args.port, args.certificate, args.ca_file)
        atomic_public(args.output, (json.dumps(value) + '\n').encode(), mode=0o644)
    except (ValueError, OSError, subprocess.SubprocessError):
        parser.exit(1, 'ERROR: mqtt_endpoint_verification_failed\n')
    print(json.dumps({'host': value['host'], 'port': value['port'], 'output': args.output}))


if __name__ == '__main__': main()
