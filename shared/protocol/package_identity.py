"""Empaqueta archivos de identidad sin incluir credenciales ni dependencias."""
import hashlib
from pathlib import Path
import re
import sys
import tarfile

ROOT=Path(__file__).resolve().parents[2]


def files(component):
    if component in ('gateway','gateway-runtime'):
        script=ROOT/'gateway/pi-service/install_identity.sh'
        match=re.search(r'ml_files=\((.*?)\)',script.read_text(),re.S)
        shared = {'pi-service/durable_queue.py': 'server/consumer/durable_queue.py'}
        names=[shared.get(name, 'gateway/'+name) for name in match[1].split()]
        if component=='gateway-runtime':
            names=[name for name in names if not Path(name).name.startswith(('nodo.bin','nodo-app.bin'))]
        names+=['gateway/pi-service/install_identity.sh']
    elif component=='server':
        names=['server/install_identity.sh','server/consumer/consumer_service.py',
               'server/consumer/identity_ingest.py','server/consumer/health.py','server/db/apply_migrations.sh',
               'server/lib/consumer_runtime.py',
               'server/db/migrations/006_physical_identity.sql','server/db/migrations/010_node_locations.sql',
               'server/db/migrations/011_sample_read_statuses.sql','server/db/migrations/012_catalog_assembly.sql',
               'server/db/migrations/013_identity_assignments.sql',
               'gateway/pi-service/node_locations.py','gateway/pi-service/modbus_command.py']
    else:
        raise ValueError('El componente debe ser gateway, gateway-runtime o server.')
    for name in names:
        if not (ROOT/name).is_file(): raise ValueError('Falta el archivo '+name)
    return names


def validate_images():
    sys.path.insert(0,str(ROOT/'tools'))
    from node_package import verify_distribution
    version,_=verify_distribution(ROOT)
    return version


def package(component,destination):
    names=files(component)
    if component=='gateway': print('Firmware:',validate_images())
    with tarfile.open(destination,'w:gz') as archive:
        for name in names: archive.add(ROOT/name,arcname=name,recursive=False)
    path=Path(destination)
    print('Paquete:',path.resolve(),'Archivos:',len(names),'Bytes:',path.stat().st_size)
    print('SHA256:',hashlib.sha256(path.read_bytes()).hexdigest())


if __name__=='__main__':
    if len(sys.argv)!=3: raise SystemExit('Uso: package_identity.py gateway|gateway-runtime|server ruta_del_paquete')
    try: package(sys.argv[1],sys.argv[2])
    except (ValueError,OSError) as error: raise SystemExit(str(error))
