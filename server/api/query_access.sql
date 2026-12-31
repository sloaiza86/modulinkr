-- Acceso de consulta aislado de los permisos de ingesta y de la API.
BEGIN;
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='modulinkr-query') THEN
        CREATE ROLE "modulinkr-query" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname='modulinkr-query' AND
               (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR NOT rolcanlogin))
       OR EXISTS (SELECT FROM pg_auth_members WHERE member='modulinkr-query'::regrole) THEN
        RAISE EXCEPTION 'query_service_role_invalid';
    END IF;
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO "modulinkr-query"',current_database());
END $$;

CREATE SCHEMA IF NOT EXISTS modulinkr_queries;
REVOKE ALL ON SCHEMA modulinkr_queries FROM PUBLIC;
GRANT USAGE ON SCHEMA modulinkr_queries TO "modulinkr-api", "modulinkr-query";
CREATE TABLE IF NOT EXISTS modulinkr_queries.clients (
    client_id text PRIMARY KEY CHECK(client_id ~ '^mlq_[0-9a-f]{24}$'),
    role_id oid NOT NULL,
    deployment text NOT NULL CHECK(deployment ~ '^[0-9a-f]{12}$'),
    name text NOT NULL CHECK(length(name) BETWEEN 1 AND 64),
    fingerprint text UNIQUE NOT NULL CHECK(fingerprint ~ '^SHA256:[a-zA-Z0-9+/]{43}$'),
    created_at bigint NOT NULL
);
CREATE TABLE IF NOT EXISTS modulinkr_queries.health (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    host_key text NOT NULL,
    updated_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS modulinkr_queries.episodes (
    deployment text NOT NULL,
    episode_id text NOT NULL,
    rule_id text NOT NULL,
    opened_at bigint NOT NULL,
    closed_at bigint,
    observed_at bigint,
    value double precision,
    PRIMARY KEY (deployment, episode_id)
);
GRANT SELECT ON modulinkr_queries.clients, modulinkr_queries.health TO "modulinkr-api";
GRANT SELECT, INSERT, UPDATE, DELETE ON modulinkr_queries.episodes TO "modulinkr-api";
GRANT SELECT (client_id, fingerprint, role_id) ON modulinkr_queries.clients TO "modulinkr-query";
GRANT SELECT, INSERT, UPDATE ON modulinkr_queries.health TO "modulinkr-query";

-- La instalación actualiza las vistas existentes sin recrear los usuarios de consulta.
CREATE OR REPLACE FUNCTION modulinkr_queries.refresh_views(target text)
RETURNS void LANGUAGE plpgsql STRICT SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    scope text := 'ml_' || target;
    exposed text := 'query_' || target;
BEGIN
    IF target !~ '^[0-9a-f]{12}$' OR to_regclass(format('%I.samples',scope)) IS NULL THEN
        RAISE EXCEPTION 'query_access_invalid';
    END IF;
    -- Puede haber medidas antes de que llegue el primer evento del despliegue.
    IF to_regclass(format('%I.operational_events',scope)) IS NULL THEN
        EXECUTE format('CREATE TABLE IF NOT EXISTS %I.operational_events (LIKE public.operational_events INCLUDING ALL)',scope);
        EXECUTE format('GRANT SELECT ON %I.operational_events TO "modulinkr-api"',scope);
    END IF;
    EXECUTE format('CREATE SCHEMA IF NOT EXISTS %I',exposed);
    EXECUTE format('REVOKE ALL ON SCHEMA %I FROM PUBLIC',exposed);
    -- La posición puede cambiar al reordenar un catálogo. Se recupera por UID y versión de la muestra.
    EXECUTE format($view$CREATE OR REPLACE VIEW %1$I.measurements WITH (security_barrier=true) AS
        SELECT s.sample_id, s.ts AS measured_at, s.received_at, s.origin AS node_id, s.device_uid,
               s.catalog_tag, v.channel_id, v.value, s.source, quality.status,
               CASE WHEN quality.status IS NULL THEN 'unknown'
                    WHEN quality.status & 15 = 0 THEN 'good' ELSE 'error' END AS quality
        FROM %2$I.samples s JOIN %2$I.sample_values v USING(sample_id)
        LEFT JOIN %2$I.identity_catalogs i ON i.device_uid=s.device_uid AND i.tag=s.catalog_tag AND i.origin=s.origin
        CROSS JOIN LATERAL (SELECT s.read_statuses ->> (array_position(i.channel_ids,v.channel_id)-1) AS reading) meta
        CROSS JOIN LATERAL (SELECT CASE WHEN meta.reading ~ '^[0-9]{1,3}$' THEN meta.reading::int END AS status) quality
        $view$,exposed,scope);
    EXECUTE format($view$CREATE OR REPLACE VIEW %1$I.catalog WITH (security_barrier=true) AS
        SELECT c.channel_id,i.origin AS node_id,c.read_id,c.name,c.unit,c.active_from,c.active_to,
               i.device_uid,i.tag AS catalog_tag,coalesce(i.catalog_json->>'name',i.catalog_json->>'node_name',
                    CASE WHEN n.device_uid=i.device_uid THEN n.name END) AS node_name,
               m.device AS device_index,coalesce(r.reading->>'device_name',d.descriptor->>'name',
                   (SELECT w->>'device_name' FROM jsonb_array_elements(i.catalog_json->'writes') w
                    WHERE w->>'device'=m.device::text LIMIT 1)) AS device_name,
               CASE WHEN r.reading->>'slave_id' ~ '^[0-9]{1,3}$' THEN (r.reading->>'slave_id')::int
                    WHEN d.descriptor->>'slave_id' ~ '^[0-9]{1,3}$' THEN (d.descriptor->>'slave_id')::int END AS slave_id
        FROM %2$I.identity_catalogs i
        CROSS JOIN LATERAL unnest(i.channel_ids) WITH ORDINALITY AS channels(channel_id,position)
        JOIN %2$I.channels c ON c.channel_id=channels.channel_id
        JOIN %2$I.nodes n ON n.node_id=i.origin
        CROSS JOIN LATERAL (SELECT (i.catalog_json->'reads')->(channels.position::int-1) AS reading) r
        CROSS JOIN LATERAL (SELECT CASE WHEN r.reading->>'device' ~ '^[0-3]$' THEN (r.reading->>'device')::int END AS device) m
        CROSS JOIN LATERAL (SELECT (i.catalog_json->'raw_modbus'->'devices')->m.device AS descriptor) d
        $view$,exposed,scope);
    EXECUTE format('CREATE OR REPLACE VIEW %I.events WITH (security_barrier=true) AS
        SELECT event_id, occurred_at, observed_at, received_at, origin AS node_id, device_uid, code, level, source
        FROM %I.operational_events',exposed,scope);
    EXECUTE format('CREATE OR REPLACE VIEW %I.alarms WITH (security_barrier=true) AS
        SELECT episode_id,rule_id,to_timestamp(opened_at) AS opened_at,to_timestamp(closed_at) AS closed_at,
               to_timestamp(observed_at) AS observed_at,value
        FROM modulinkr_queries.episodes WHERE deployment=%L',exposed,target);
END $$;
REVOKE ALL ON FUNCTION modulinkr_queries.refresh_views(text) FROM PUBLIC;

DO $$
DECLARE target text;
BEGIN
    FOR target IN SELECT DISTINCT deployment FROM modulinkr_queries.clients LOOP
        PERFORM modulinkr_queries.refresh_views(target);
    END LOOP;
END $$;

-- El rol de la API solo ejecuta estas operaciones con identificadores de formato cerrado.
CREATE OR REPLACE FUNCTION modulinkr_queries.provision(
    target text, login text, label text, key_hash text, verifier text
) RETURNS void LANGUAGE plpgsql STRICT SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    scope text := 'ml_' || target;
    exposed text := 'query_' || target;
BEGIN
    IF target !~ '^[0-9a-f]{12}$' OR login !~ '^mlq_[0-9a-f]{24}$'
       OR verifier !~ '^SCRAM-SHA-256\$4096:[A-Za-z0-9+/=]{24}\$[A-Za-z0-9+/=]{44}:[A-Za-z0-9+/=]{44}$'
       OR to_regclass(format('%I.samples',scope)) IS NULL
       OR EXISTS (SELECT FROM pg_roles WHERE rolname=login) THEN
        RAISE EXCEPTION 'query_access_invalid';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext('modulinkr_queries'),hashtext(target));
    IF (SELECT count(*) FROM modulinkr_queries.clients WHERE deployment=target) >= 32 THEN
        RAISE EXCEPTION 'external_database_limit' USING ERRCODE='54000';
    END IF;
    PERFORM modulinkr_queries.refresh_views(target);
    EXECUTE format('CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
                    NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 4 PASSWORD %L',login,verifier);
    IF has_schema_privilege(login,'public','CREATE')
       OR has_table_privilege(login,format('%I.samples',scope),'SELECT,INSERT,UPDATE,DELETE') THEN
        RAISE EXCEPTION 'query_inherited_privileges';
    END IF;
    EXECUTE format('ALTER ROLE %I SET search_path=%I,pg_catalog',login,exposed);
    EXECUTE format('ALTER ROLE %I SET default_transaction_read_only=on',login);
    EXECUTE format('ALTER ROLE %I SET statement_timeout=''30s''',login);
    EXECUTE format('ALTER ROLE %I SET idle_in_transaction_session_timeout=''30s''',login);
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO %I',current_database(),login);
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO %I',exposed,login);
    EXECUTE format('GRANT SELECT ON %1$I.measurements,%1$I.catalog,%1$I.events,%1$I.alarms TO %2$I',exposed,login);
    INSERT INTO modulinkr_queries.clients VALUES(login,login::regrole::oid,target,label,key_hash,
                                                 floor(extract(epoch FROM clock_timestamp()))::bigint);
END $$;

CREATE OR REPLACE FUNCTION modulinkr_queries.revoke_client(target text, login text)
RETURNS boolean LANGUAGE plpgsql STRICT SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    exposed text := 'query_' || target;
    previous oid;
BEGIN
    IF target !~ '^[0-9a-f]{12}$' OR login !~ '^mlq_[0-9a-f]{24}$' THEN RETURN false; END IF;
    PERFORM pg_advisory_xact_lock(hashtext('modulinkr_queries'),hashtext(target));
    DELETE FROM modulinkr_queries.clients WHERE deployment=target AND client_id=login
        RETURNING role_id INTO previous;
    IF NOT FOUND THEN RETURN false; END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE oid=previous AND rolname=login AND NOT rolsuper) THEN
        EXECUTE format('ALTER ROLE %I NOLOGIN PASSWORD NULL',login);
        PERFORM pg_terminate_backend(pid) FROM pg_stat_activity WHERE usesysid=previous;
        EXECUTE format('REVOKE SELECT ON %1$I.measurements,%1$I.catalog,%1$I.events,%1$I.alarms FROM %2$I',exposed,login);
        EXECUTE format('REVOKE USAGE ON SCHEMA %I FROM %I',exposed,login);
        EXECUTE format('REVOKE CONNECT ON DATABASE %I FROM %I',current_database(),login);
        BEGIN
            EXECUTE format('DROP ROLE %I',login);
        EXCEPTION WHEN dependent_objects_still_exist THEN
            -- Si existen dependencias se conserva el rol sin permiso de acceso.
            NULL;
        END;
    END IF;
    RETURN true;
END $$;
REVOKE ALL ON FUNCTION modulinkr_queries.provision(text,text,text,text,text),
                       modulinkr_queries.revoke_client(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION modulinkr_queries.provision(text,text,text,text,text),
                          modulinkr_queries.revoke_client(text,text) TO "modulinkr-api";
COMMIT;
