"""Resuelve nombres históricos sin atribuir una muestra a un dispositivo nuevo."""


def device_label(catalog, entry):
    device = entry.get('device')
    name = entry.get('device_name')
    name = name if isinstance(name, str) else ''
    if type(device) is not int or device < 0:
        return name
    raw = catalog.get('raw_modbus')
    devices = raw.get('devices') if isinstance(raw, dict) else None
    if isinstance(devices, list) and device < len(devices):
        item = devices[device]
        if (isinstance(item, dict) and isinstance(item.get('name'), str) and item['name'] and
                entry.get('slave_id', item.get('slave_id')) == item.get('slave_id')):
            return item['name']
    for action in catalog.get('writes') or []:
        if (action.get('device') == device and isinstance(action.get('device_name'), str) and
                action['device_name'] and entry.get('slave_id', action.get('slave_id')) == action.get('slave_id', entry.get('slave_id'))):
            return action['device_name']
    return name or (f"Modbus {entry['slave_id']}" if entry.get('slave_id') else '')


def label_channel_devices(cur, nodes):
    """Asocia cada canal con el dispositivo de su catálogo sin exponer la configuración."""
    channels = {(node['node_id'], channel['channel_id']): channel
                for node in nodes for channel in node['channels']}
    if not channels:
        return []
    cur.execute("""SELECT i.origin, i.channel_ids, i.catalog_json, active.device_uid IS NOT NULL,
                          i.device_uid, (SELECT NOT h.active FROM modulinkr_configuration.node_activation_changes h
                              WHERE h.deployment_id=substr(current_schema(),4) AND h.device_uid=i.device_uid
                              ORDER BY h.changed_at DESC,h.change_id DESC LIMIT 1)
                   FROM identity_catalogs i
                   LEFT JOIN node_location_configs active
                     ON active.device_uid = i.device_uid AND active.origin = i.origin AND active.catalog_tag = i.tag
                   WHERE i.channel_ids && %s::bigint[]""", ([cid for _, cid in channels],))
    choices = {}
    retired = {}
    labels = {}
    for origin, ids, catalog, current, uid, inactive in cur:
        if inactive:
            label = catalog.get('name') or catalog.get('node_name')
            if label:
                labels.setdefault((origin, uid), {}).setdefault(bool(current), set()).add(label)
            for cid in ids:
                retired[origin, cid] = uid
        for cid, reading in zip(ids, catalog.get('reads') or []):
            key = (origin, cid)
            if key not in channels or not isinstance(reading, dict):
                continue
            index = reading.get('device')
            if type(index) is not int or index < 0:
                index = None
            name = device_label(catalog, reading)
            if index is None and not name:
                continue
            choices.setdefault(key, {}).setdefault(bool(current), set()).add((index, name))
    for key, by_status in choices.items():
        # Si cambió el nombre se prefiere el catálogo vigente. Sin él solo se atribuye lo inequívoco.
        candidates = by_status.get(True) or by_status[False]
        indexes = {index for index, _ in candidates}
        if len(indexes) != 1:
            continue
        index = indexes.pop()
        if index is not None:
            channels[key]['device'] = index
        names = {name for _, name in candidates if name}
        if len(names) == 1:
            channels[key]['device_name'] = names.pop()

    # Tras reutilizar un número se conserva el nombre de cada equipo de baja.
    result = []
    for node in nodes:
        origin = node['node_id']
        groups = {}
        for channel in node['channels']:
            uid = retired.get((origin, channel['channel_id'])) if channel['previous'] else None
            groups.setdefault(uid, []).append(channel)
        for uid in sorted(groups, key=lambda value: value or ''):
            name = node['name']
            if uid is not None:
                by_status = labels.get((origin, uid), {})
                names = by_status.get(True) or by_status.get(False, set())
                name = next(iter(names)) if len(names) == 1 else str(origin)
            result.append(dict(node, name=name, channels=groups[uid]))
    return result


def reading_labels(cur, channel_ids):
    if not channel_ids:
        return {}
    cur.execute("""SELECT device_uid, tag, origin, channel_ids, catalog_json
                   FROM identity_catalogs WHERE channel_ids && %s::bigint[]""", (channel_ids,))
    selected = set(channel_ids)
    labels = {}
    for uid, tag, origin, assigned, catalog in cur:
        for channel_id, reading in zip(assigned, catalog.get('reads') or []):
            if channel_id in selected:
                labels[uid, tag, origin, channel_id] = (
                    catalog.get('name') or '', device_label(catalog, reading), reading.get('name') or '')
    return labels


def write_labels(cur, records):
    """Solo se reutiliza el nombre si los catálogos de esa identidad coinciden."""
    uids = sorted({row['device_uid'] for row in records if row['device_uid']})
    if not uids:
        return
    cur.execute("""SELECT device_uid, origin, catalog_json FROM identity_catalogs
                   WHERE device_uid = ANY(%s)""", (uids,))
    names = {}
    devices = {}
    for uid, origin, catalog in cur:
        if catalog.get('name'):
            names.setdefault((uid, origin), set()).add(catalog['name'])
        for action in catalog.get('writes') or []:
            label = device_label(catalog, action)
            if not label:
                continue
            key = (uid, origin, action.get('device'), action.get('id'))
            devices.setdefault((*key, None), set()).add(label)
            if action.get('signature') is not None:
                fingerprint = f"{action['signature']}:{action.get('read_signature') or 0}"
                devices.setdefault((*key, fingerprint), set()).add(label)
    for row in records:
        key = (row['device_uid'], row['origin'])
        node_names = names.get(key, ())
        if not row['node_name'] and len(node_names) == 1:
            row['node_name'] = next(iter(node_names))
        labels = devices.get((*key, row['device'], row['action_key'], row['action_fingerprint']), ())
        if not row['device_name'] and len(labels) == 1:
            row['device_name'] = next(iter(labels))


def csv_text(value):
    """Evita que un nombre aportado por un equipo se interprete como una fórmula."""
    text = str(value or '')
    return "'" + text if text.lstrip().startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r', '\n')) else text
