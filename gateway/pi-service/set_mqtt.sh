#!/bin/bash -p
# Conserva el endpoint MQTT y activa su recarga sin reiniciar las comunicaciones.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
test "$(id -u)" -eq 0 || { printf 'ERROR: root_required\n' >&2; exit 1; }
test "$#" -eq 0 || { printf 'ERROR: mqtt_arguments_invalid\n' >&2; exit 1; }
exec /usr/bin/python3 -I -c '
import fcntl,json,os,re,sys,tempfile
from pathlib import Path
target=Path("/etc/modulinkr/gateway.env")
if target.is_symlink() or not target.is_file():raise SystemExit("ERROR: gateway_environment_missing")
raw=sys.stdin.read(1025)
try:
    body=json.loads(raw)
    if len(raw)>1024 or not isinstance(body,dict) or set(body)!={"host","port"}:raise ValueError()
    if not isinstance(body["host"],str) or not re.fullmatch("[A-Za-z0-9.:-]{1,253}",body["host"]):raise ValueError()
    if type(body["port"]) is not int or not 1<=body["port"]<=65535:raise ValueError()
except (ValueError,TypeError):raise SystemExit("ERROR: mqtt_configuration_invalid")
directory=target.parent/"mqtt-client"
if not directory.is_dir() or directory.is_symlink():raise SystemExit("ERROR: mqtt_identity_directory_missing")
values={"MODULINKR_MQTT_HOST":body["host"],"MODULINKR_MQTT_PORT":str(body["port"]),
        "MODULINKR_MQTT_TLS":"1","MODULINKR_MQTT_TLS_INSECURE":"0", "MODULINKR_MQTT_AUTHENTICATION":"client_certificate",
        "MODULINKR_MQTT_CAFILE":str(directory/"gateway/broker-ca.pem"),
        "MODULINKR_MQTT_CERTFILE":str(directory/"gateway/client.pem"),"MODULINKR_MQTT_KEYFILE":str(directory/"gateway/client.key")}
removed=set(values)|{"MODULINKR_MQTT_USER","MODULINKR_MQTT_PASS"}
def atomic(path,content,mode):
    descriptor,temporary=tempfile.mkstemp(prefix=".mqtt-",dir=path.parent)
    try:
        with os.fdopen(descriptor,"w") as output:
            os.fchmod(output.fileno(),mode);output.write(content);output.flush();os.fsync(output.fileno())
        os.replace(temporary,path)
    finally:
        if os.path.exists(temporary):os.unlink(temporary)
descriptor=os.open(target.parent/"mqtt-configuration.lock",os.O_CREAT|os.O_WRONLY|os.O_NOFOLLOW,0o600)
with os.fdopen(descriptor,"w") as lock:
    fcntl.flock(lock,fcntl.LOCK_EX)
    lines=[line for line in target.read_text().splitlines() if line.partition("=")[0] not in removed]
    atomic(target,"\n".join(lines+[key+"="+value for key,value in values.items()])+"\n",0o600)
    atomic(directory/"connection.json",json.dumps(body)+"\n",0o644)
print("MQTT configuration updated")
'
