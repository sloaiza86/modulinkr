BEGIN;

CREATE TABLE public.identity_catalog_assembly_parts (
    origin smallint NOT NULL CHECK (origin BETWEEN 1 AND 254),
    device_uid text NOT NULL,
    boot_id bigint NOT NULL CHECK (boot_id BETWEEN 1 AND 4294967295),
    catalog_tag text NOT NULL,
    idx integer NOT NULL,
    total integer NOT NULL CHECK (total BETWEEN 1 AND 13),
    data bytea NOT NULL CHECK (octet_length(data) BETWEEN 1 AND 160),
    received_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (origin, device_uid, boot_id, catalog_tag, idx),
    CHECK (idx >= 0 AND idx < total)
);

CREATE TABLE public.identity_catalog_rejections (
    origin smallint NOT NULL CHECK (origin BETWEEN 1 AND 254),
    device_uid text NOT NULL,
    boot_id bigint NOT NULL,
    catalog_tag text NOT NULL,
    reason text NOT NULL,
    detail jsonb NOT NULL,
    first_seen timestamptz NOT NULL DEFAULT now(),
    last_seen timestamptz NOT NULL DEFAULT now(),
    occurrences bigint NOT NULL DEFAULT 1,
    PRIMARY KEY (origin, device_uid, boot_id, catalog_tag, reason)
);

CREATE OR REPLACE FUNCTION public.ensure_modulinkr_locations(deployment text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE scope text; reader name; entity text;
BEGIN
    scope := public.ensure_modulinkr_deployment(deployment);
    IF to_regclass(format('%I.node_location_configs',scope)) IS NOT NULL
       AND to_regclass(format('%I.node_locations',scope)) IS NOT NULL
       AND to_regclass(format('%I.identity_catalog_assembly_parts',scope)) IS NOT NULL
       AND to_regclass(format('%I.identity_catalog_rejections',scope)) IS NOT NULL
       AND has_table_privilege(session_user,format('%I.node_location_configs',scope),'UPDATE')
       AND has_table_privilege(session_user,format('%I.node_locations',scope),'UPDATE')
       AND has_table_privilege(session_user,format('%I.identity_catalog_assembly_parts',scope),'DELETE')
       AND has_table_privilege(session_user,format('%I.identity_catalog_rejections',scope),'UPDATE') THEN
        RETURN scope;
    END IF;
    FOREACH entity IN ARRAY ARRAY['node_location_configs','node_locations'] LOOP
        IF to_regclass(format('%I.%I',scope,entity)) IS NULL THEN
            EXECUTE format('CREATE TABLE %I.%I (LIKE public.%I INCLUDING ALL)',scope,entity,entity);
        END IF;
        EXECUTE format('GRANT SELECT,INSERT,UPDATE ON %I.%I TO %I',scope,entity,session_user);
        FOR reader IN SELECT role_name FROM public.deployment_readers LOOP
            EXECUTE format('GRANT SELECT ON %I.%I TO %I',scope,entity,reader);
        END LOOP;
    END LOOP;
    FOREACH entity IN ARRAY ARRAY['identity_catalog_assembly_parts','identity_catalog_rejections'] LOOP
        IF to_regclass(format('%I.%I',scope,entity)) IS NULL THEN
            EXECUTE format('CREATE TABLE %I.%I (LIKE public.%I INCLUDING ALL)',scope,entity,entity);
        END IF;
        EXECUTE format('GRANT SELECT,INSERT,UPDATE ON %I.%I TO %I',scope,entity,session_user);
    END LOOP;
    EXECUTE format('GRANT DELETE ON %I.identity_catalog_assembly_parts TO %I',scope,session_user);
    EXECUTE format('ALTER TABLE %I.quarantine ADD COLUMN IF NOT EXISTS read_statuses jsonb',scope);
    RETURN scope;
END;
$$;

DO $$
DECLARE deployment text;
BEGIN
    FOR deployment IN SELECT substring(nspname FROM 4) FROM pg_namespace WHERE nspname ~ '^ml_[0-9a-f]{12}$' LOOP
        PERFORM public.ensure_modulinkr_locations(deployment);
    END LOOP;
END $$;

COMMIT;
