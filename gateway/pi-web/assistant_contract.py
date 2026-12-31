"""Contrato del borrador y validación de operaciones Modbus."""
import hashlib
import re
import unicodedata
import sys
from pathlib import Path
from typing import Literal
from node_contract import MESH_BYTES, USB_BYTES, catalog_bytes, compact, size, valid_write_id
from pydantic import BaseModel, ConfigDict, Field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pi-service"))
from modbus_raw import crc16


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Draft(Model):
    draft_id: str = Field(min_length=1, max_length=120)
    device_key: str = Field(min_length=1, max_length=100)
    revision: str = Field(min_length=1, max_length=160)
    devices: list[dict] = Field(max_length=4)
    node_name_bytes: int = Field(ge=0, le=32)
    location_bytes: int = Field(ge=0, le=512)
    configuration_bytes: int = Field(gt=0, le=USB_BYTES)
    mesh_bytes: int | None = Field(default=None, gt=0, le=USB_BYTES)
    transport: Literal["usb", "mesh"] = "mesh"

FUNCTIONS = {1: "read_coils", 2: "read_discrete_inputs", 3: "read_holding_registers",
             4: "read_input_registers", 5: "write_single_coil", 6: "write_single_register",
             15: "write_multiple_coils", 16: "write_multiple_registers"}

FIELDS = ("function", "address", "count", "type", "byte_order", "scale", "offset", "unit")


def signature(value):
    return hashlib.sha256(compact(value).encode()).hexdigest()[:20]


def pdu(reference, convention, function, radix=None):
    if not isinstance(reference, str):
        return None
    value = reference.strip()
    if not value or len(value) > 14:
        return None
    marked = re.fullmatch(r"(?:0x([0-9a-f]+)|([0-9a-f]+)\s*(?:hex|h))", value, re.I)
    if marked:
        radix = 16
        value = marked[1] or marked[2]
    if radix == 16:
        value = "".join(value.split())
    if not re.fullmatch(r"[\da-fA-F]+" if radix == 16 else r"\d+", value):
        return None
    address = int(value, radix or 10)
    if convention == "pdu":
        return address
    if convention == "one_based":
        return address - 1
    if convention == "modicon" and len(value) in (5, 6) and value.isdecimal():
        prefix = {1: "0", 2: "1", 3: "4", 4: "3", 5: "0", 6: "4", 15: "0", 16: "4"}.get(function)
        if value[0] == prefix:
            return int(value[1:]) - 1
    return None


def node_label(name, address=None, *, qualifier=""):
    """Conserva la leyenda documental y genera un nombre opcional que cabe en el nodo."""
    label = name.strip()
    limit = 32 - size(qualifier)
    if size(label) <= limit:
        return label + qualifier
    label = re.sub(r"\s*([+\-−/])\s*", r"\1", " ".join(label.split()))
    tokens = re.split(r"([^\W\d_]+)", label)
    # Se mantienen los números de fase o canal, los signos y el orden de las palabras.
    while size("".join(tokens)) > limit:
        words = [i for i in range(1, len(tokens), 2) if len(tokens[i].rstrip(".")) > 3]
        if not words:
            break
        index = max(words, key=lambda i: size(tokens[i]))
        word = tokens[index].rstrip(".")
        excess = size("".join(tokens)) - limit
        tokens[index] = word[:max(3, len(word) - excess - 1)] + "."
    label = "".join(tokens)
    if size(label) <= limit:
        return label + qualifier
    suffix = qualifier or (f" #{address}" if address is not None else "…")
    return label.encode()[:32 - size(suffix)].decode("utf-8", "ignore").rstrip() + suffix


def relation(op, others):
    identical = False
    for other in others:
        if op["function"] != other.get("function"):
            if {op["function"], other.get("function")} not in ({"write_single_coil", "write_multiple_coils"}, {"write_single_register", "write_multiple_registers"}):
                continue
        a, b = op["address"], other.get("address")
        if not isinstance(b, int):
            continue
        if a < b + int(other.get("count", 1)) and b < a + op["count"]:
            defaults = {"count": 1, "scale": 1, "offset": 0, "unit": ""}
            if all(op.get(f, defaults.get(f)) == other.get(f, defaults.get(f)) for f in FIELDS):
                identical = True
            else:
                return "conflict"
    return "existing" if identical else "new"


def allocate(name, used):
    stem = re.sub("[^a-z0-9]+", "_", unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()).strip("_") or "op"
    stem = (stem + "_") if len(stem) == 1 else stem
    for n in range(1000):
        suffix = str(n) if n else ""
        key = stem[:8 - len(suffix)] + suffix
        if key not in used:
            return key
    raise ValueError("invalid_draft")


def draft_capacity(devices, target, draft, total_bytes):
    issues = []
    reads = sum(len(d["reads"]) for d in devices)
    # Se replica la estimación de cfg::load. Una ubicación ausente se almacena como "null".
    location_bytes = max(draft.location_bytes, 4)
    catalog = catalog_bytes(devices, draft.node_name_bytes, location_bytes)
    ids = []
    addresses = set()
    for d in devices:
        pause = d.get("inter_read_ms", 250)
        if (not 1 <= size(d.get("name", "")) <= 16 or type(pause) is not int or not 0 <= pause <= 5000
                or d.get("read_mode", "grouped") not in ("grouped", "individual")):
            issues.append("invalid_draft")
        if "slave_id" in d:
            address = d["slave_id"]
            if type(address) is not int or not 1 <= address <= 247 or address in addresses:
                issues.append("invalid_draft")
            addresses.add(address)
        local = []
        for kind in ("reads", "writes"):
            for op in d[kind]:
                ident = op.get("id", "")
                if (not isinstance(ident, str) or not 1 <= size(ident) <= 8 or "\0" in ident
                        or kind == "writes" and not valid_write_id(ident)):
                    issues.append("invalid_existing_id")
                address, count = op.get("address"), op.get("count", 1)
                if (type(address) is not int or type(count) is not int or not 0 <= address <= 65535
                        or not 1 <= count <= 125 or address + count > 65536):
                    issues.append("invalid_draft")
                local.append(ident)
                if kind == "reads":
                    ids.append(ident)
                if kind == "writes":
                    ui = size(compact(op["ui"])) if op.get("ui") else 0
                    if ui > 320:
                        issues.append("description_too_long")
        if len(set(local)) != len(local) or len(d["writes"]) > 4:
            issues.append("device_capacity")
    if len(set(ids)) != len(ids) or reads > 8:
        issues.append("node_capacity")
    warnings = [] if reads else ["catalog_without_reads"]
    if catalog > 2048 or total_bytes > (USB_BYTES if draft.transport == "usb" else MESH_BYTES):
        issues.append("configuration_size")
    elif draft.transport == "usb" and total_bytes - draft.configuration_bytes + (draft.mesh_bytes or draft.configuration_bytes) > MESH_BYTES:
        warnings.append("usb_only")
    writes = sum(len(d["writes"]) for d in devices)
    capacity = {"reads_remaining": 8 - reads, "writes_remaining": min(4 - len(target["writes"]), 16 - writes),
                "catalog_bytes": catalog, "configuration_bytes": total_bytes}
    return capacity, warnings, issues
