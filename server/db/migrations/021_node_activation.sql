BEGIN;

-- Se guarda cada cambio con el UID que ocupaba el número. Así, una entrega tardía
-- se evalúa en el momento de la captura, incluso después de una reactivación.
CREATE TABLE IF NOT EXISTS modulinkr_configuration.node_activation_changes (
    change_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    deployment_id text NOT NULL CHECK (deployment_id ~ '^[0-9a-f]{12}$' AND deployment_id <> '000000000000'),
    operation_id text NOT NULL CHECK (operation_id ~ '^[0-9a-f]{32}$'),
    node_id smallint NOT NULL CHECK (node_id BETWEEN 1 AND 254),
    device_uid text NOT NULL CHECK (device_uid ~ '^[0-9a-f]{12}$' AND device_uid <> '000000000000'),
    active boolean NOT NULL,
    changed_at bigint NOT NULL CHECK (changed_at > 0),
    UNIQUE (deployment_id, operation_id)
);
CREATE INDEX IF NOT EXISTS node_activation_device_time ON modulinkr_configuration.node_activation_changes
    (deployment_id, device_uid, changed_at DESC, change_id DESC);

-- El bloqueo coincide con el de la ingesta. Solo esta operación modifica la
-- asignación desde la API. Las muestras y sus definiciones quedan intactas.
CREATE OR REPLACE FUNCTION modulinkr_configuration.set_node_active(
    deployment text, origin integer, uid text, operation text, enabled boolean
) RETURNS bigint LANGUAGE plpgsql STRICT SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    scope text := 'ml_' || deployment;
    previous modulinkr_configuration.node_activation_changes%ROWTYPE;
    binding text;
    conflict boolean;
    assigned bigint[];
    label text;
    boundary bigint;
BEGIN
    IF deployment !~ '^[0-9a-f]{12}$' OR uid !~ '^[0-9a-f]{12}$' OR operation !~ '^[0-9a-f]{32}$'
       OR origin NOT BETWEEN 1 AND 254 OR to_regclass(format('%I.nodes',scope)) IS NULL THEN
        RETURN NULL;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(scope,0));
    SELECT * INTO previous FROM modulinkr_configuration.node_activation_changes
        WHERE deployment_id=deployment AND operation_id=operation;
    IF FOUND THEN
        IF (previous.node_id,previous.device_uid,previous.active)=(origin,uid,enabled) THEN
            RETURN previous.changed_at;
        END IF;
        RETURN NULL;
    END IF;
    EXECUTE format('SELECT device_uid FROM %I.nodes WHERE node_id=$1 FOR UPDATE',scope)
        INTO binding USING origin;
    SELECT * INTO previous FROM modulinkr_configuration.node_activation_changes
        WHERE deployment_id=deployment AND device_uid=uid
        ORDER BY changed_at DESC, change_id DESC LIMIT 1;
    -- El reloj de las muestras se expresa en segundos. La baja incluye como
    -- último segundo válido el que ya estaba en curso al recibir la petición.
    boundary := greatest(floor(extract(epoch FROM clock_timestamp()))::bigint
                         + CASE WHEN enabled THEN 0 ELSE 1 END, previous.changed_at);
    IF enabled THEN
        IF previous.active IS DISTINCT FROM false OR previous.node_id<>origin OR binding IS NOT NULL THEN
            RETURN NULL;
        END IF;
        EXECUTE format('SELECT EXISTS(SELECT FROM %1$I.nodes WHERE device_uid=$1)
            OR EXISTS(SELECT FROM %1$I.identity_incidents WHERE origin=$2
                AND kind IN (''node_conflict'',''catalog_conflict''))',scope) INTO conflict USING uid,origin;
        IF conflict THEN RETURN NULL; END IF;
        EXECUTE format('SELECT i.channel_ids,i.catalog_json->>''name''
            FROM %1$I.node_location_configs a JOIN %1$I.identity_catalogs i
                ON i.device_uid=a.device_uid AND i.origin=a.origin AND i.tag=a.catalog_tag
            WHERE a.device_uid=$1 AND a.origin=$2',scope) INTO assigned,label USING uid,origin;
        IF assigned IS NULL THEN RETURN NULL; END IF;
        EXECUTE format('UPDATE %I.nodes SET device_uid=$1,name=coalesce(nullif($2,''''),''Nodo ''||$3)
            WHERE node_id=$3',scope) USING uid,label,origin;
        EXECUTE format('UPDATE %I.channels SET active_to=NULL,position=array_position($1,channel_id)-1
            WHERE node_id=$2 AND channel_id=ANY($1)',scope) USING assigned,origin;
    ELSE
        IF binding IS DISTINCT FROM uid THEN RETURN NULL; END IF;
        EXECUTE format('UPDATE %I.channels SET active_to=to_timestamp($1)
            WHERE node_id=$2 AND active_to IS NULL',scope) USING boundary,origin;
        EXECUTE format('UPDATE %I.nodes SET device_uid=NULL WHERE node_id=$1',scope) USING origin;
    END IF;
    INSERT INTO modulinkr_configuration.node_activation_changes
        (deployment_id,operation_id,node_id,device_uid,active,changed_at)
        VALUES(deployment,operation,origin,uid,enabled,boundary);
    RETURN boundary;
END $$;
REVOKE ALL ON FUNCTION modulinkr_configuration.set_node_active(text,integer,text,text,boolean) FROM PUBLIC;

DO $$
DECLARE consumer name;
BEGIN
    FOR consumer IN SELECT rolname FROM pg_roles WHERE rolname IN ('modulinkr','modulinkr_consumer') LOOP
        EXECUTE format('GRANT USAGE ON SCHEMA modulinkr_configuration TO %I',consumer);
        EXECUTE format('GRANT SELECT ON modulinkr_configuration.node_activation_changes TO %I',consumer);
    END LOOP;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname='modulinkr-api') THEN
        GRANT USAGE ON SCHEMA modulinkr_configuration TO "modulinkr-api";
        GRANT SELECT ON modulinkr_configuration.node_activation_changes TO "modulinkr-api";
        GRANT EXECUTE ON FUNCTION modulinkr_configuration.set_node_active(text,integer,text,text,boolean)
            TO "modulinkr-api";
    END IF;
END $$;

COMMIT;
