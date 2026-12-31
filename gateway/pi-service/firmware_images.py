"""Escritura USB que conserva la partición NVS del nodo."""
from pathlib import Path
import hashlib
import re
import struct
import sys


def flash_parts(data):
    if len(data)<=0x10000: raise ValueError('La imagen completa del nodo está truncada.')
    nvs=[]
    for position in range(0x8000,0x9000,32):
        magic,kind,subtype,offset,size=struct.unpack_from('<HBBII',data,position)
        if magic!=0x50AA: break
        if kind==1 and subtype==2: nvs.append((offset,size))
    if nvs!=[(0x9000,0x5000)]:
        raise ValueError('La tabla de particiones no permite conservar la NVS del nodo con este instalador.')
    return [(0,data[:0x9000]),(0xE000,data[0xE000:])]


def verify_node_pair(directory, *, public_key=None, expected_version=None, sources=None, revision=None, sidecars=True):
    """Exige la misma aplicación firmada en la distribución por red y por USB."""
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_public_key
    import firmware_release
    import firmwaremeta

    app = directory / 'nodo-app.bin'
    usb = directory / 'nodo.bin'
    content = app.read_bytes()
    full = usb.read_bytes()
    if full[0x10000:] != content:
        raise ValueError('update_node_merged_application_mismatch')
    flash_parts(full)
    if public_key is None:
        public_key = firmware_release.public_key_pem()
    if not firmware_release.verify(content, public_key):
        raise ValueError('update_node_signature_invalid')
    point = load_pem_public_key(public_key).public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    unsigned = content[:-firmware_release.SIGNATURE_BYTES]
    if point not in unsigned:
        raise ValueError('update_node_key_does_not_match_build')
    markers = re.findall(rb'MLNODE:([a-f0-9]{64}):([a-f0-9]{40}|local)\x00', unsigned)
    if (len(markers) != 1 or sources is not None and markers[0][0].decode() != sources
            or revision is not None and markers[0][1].decode() != revision):
        raise ValueError('update_node_source_mismatch')
    version = firmwaremeta.image_version(app)
    if (not version or not firmwaremeta.release_number(version) or firmwaremeta.image_version(usb) != version
            or expected_version is not None and version.split('+')[0] != expected_version):
        raise ValueError('update_node_version_mismatch')
    digest = hashlib.sha256(content).hexdigest()
    if sidecars:
        for name, expected in (('nodo.bin.version', version), ('nodo-app.bin.version', version),
                               ('nodo-app.bin.sha256', digest)):
            if (directory / name).read_text().strip() != expected:
                raise ValueError(f'update_node_metadata_mismatch {name}')
    return version, digest


if __name__=='__main__':
    try:
        directory=Path(sys.argv[2])
        for index,(address,data) in enumerate(flash_parts(Path(sys.argv[1]).read_bytes())):
            path=directory/('image-'+str(index)+'.bin')
            path.write_bytes(data);path.chmod(0o600)
            print(hex(address));print(path)
    except (ValueError,OSError,IndexError) as error: raise SystemExit(str(error))
