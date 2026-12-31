#!/bin/bash
# Conserva el endpoint de API y retira las credenciales SQL del entorno operativo.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
test "$(id -u)" -eq 0 || { printf 'ERROR: root_required\n' >&2; exit 1; }
test "$#" -eq 0 || { printf 'ERROR: invalid_arguments\n' >&2; exit 1; }
exec /usr/bin/python3 -I -c '
import fcntl,json,os,re,stat,sys,tempfile
from pathlib import Path
from urllib.parse import urlsplit
target=Path("/etc/modulinkr/web.env")
if target.is_symlink() or not target.is_file(): raise SystemExit("ERROR: web_environment_missing")
value=sys.stdin.read(4097)
if len(value)>4096 or not value.endswith("\n") or value.count("\n")!=1 or not value.startswith("MODULINKR_API_URL="):
    raise SystemExit("ERROR: api_configuration_invalid")
url=value.strip().split("=",1)[1]
try:
    parsed=urlsplit(url)
    valid=(parsed.scheme=="https" and parsed.hostname and parsed.username is None and parsed.password is None
           and not parsed.query and not parsed.fragment and parsed.path=="/api/v1"
           and re.fullmatch(r"[A-Za-z0-9_.:\[\]-]+",parsed.netloc)
           and (parsed.port is None or 1<=parsed.port<=65535))
except ValueError: valid=False
if not valid: raise SystemExit("ERROR: api_url_invalid")
descriptor=os.open("/etc/modulinkr/web-api.lock",os.O_CREAT|os.O_WRONLY|os.O_NOFOLLOW,0o600)
with os.fdopen(descriptor,"w") as lock:
    fcntl.flock(lock,fcntl.LOCK_EX)
    existing=target.read_text().splitlines()
    pins=[line.split("=",1)[1] for line in existing if line.startswith("MODULINKR_API_TRUSTED_ORIGIN=")]
    try:
        if len(pins)!=1: raise ValueError()
        trusted=urlsplit(pins[0])
        if (trusted.scheme!="https" or trusted.username is not None or trusted.password is not None
                or trusted.path not in ("","/","/api/v1","/api/v1/") or trusted.query or trusted.fragment
                or not re.fullmatch(r"[A-Za-z0-9_.:\[\]-]+",trusted.netloc)
                or (trusted.port is not None and not 1<=trusted.port<=65535)
                or (parsed.hostname,parsed.port or 443)!=(trusted.hostname,trusted.port or 443)):
            raise ValueError()
    except ValueError:
        raise SystemExit("ERROR: api_url_untrusted") from None
    directory=target.parent/"api-client"
    data={"url":url,"trusted_origin":pins[0]}
    # El identificador de la instalación se conserva al sustituir el Gateway.
    if directory.is_dir() and not directory.is_symlink():
        try:
            descriptor=os.open(directory/"endpoint.json",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        except FileNotFoundError:
            pass
        else:
            try:
                with os.fdopen(descriptor,"rb") as source:
                    info=os.fstat(source.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022 or not 0<info.st_size<=4096:
                        raise ValueError()
                    previous=json.loads(source.read(4097))
                if not isinstance(previous,dict): raise ValueError()
                deployment=previous.get("deployment_id","")
                if not isinstance(deployment,str): raise ValueError()
                if deployment:
                    if not re.fullmatch(r"[0-9a-f]{12}",deployment): raise ValueError()
                    data["deployment_id"]=deployment
            except (OSError,ValueError):
                raise SystemExit("ERROR: api_endpoint_invalid") from None
    lines=[line for line in existing
           if not line.startswith(("MODULINKR_PG_","MODULINKR_API_URL="))]
    descriptor,temporary=tempfile.mkstemp(prefix=".web-api-",dir=target.parent)
    try:
        with os.fdopen(descriptor,"w") as output:
            os.fchmod(output.fileno(),0o600)
            output.write("\n".join(lines+["MODULINKR_API_URL="+url])+"\n")
            output.flush(); os.fsync(output.fileno())
        os.replace(temporary,target)
        if directory.is_dir() and not directory.is_symlink():
            descriptor,endpoint=tempfile.mkstemp(prefix=".endpoint-",dir=directory)
            try:
                with os.fdopen(descriptor,"w") as output:
                    os.fchmod(output.fileno(),0o644)
                    json.dump(data,output)
                    output.write("\n");output.flush();os.fsync(output.fileno())
                os.replace(endpoint,directory/"endpoint.json")
            finally:
                if os.path.exists(endpoint):os.unlink(endpoint)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)
print("API configuration updated")
'
