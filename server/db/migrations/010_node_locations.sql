BEGIN;

ALTER TABLE public.quarantine ADD COLUMN read_statuses jsonb;

CREATE TABLE public.node_location_configs (
    device_uid text PRIMARY KEY,
    origin smallint NOT NULL CHECK (origin BETWEEN 1 AND 254),
    catalog_tag text NOT NULL,
    location jsonb NOT NULL
);
CREATE TABLE public.node_locations (
    device_uid text PRIMARY KEY,
    origin smallint NOT NULL CHECK (origin BETWEEN 1 AND 254),
    latitude double precision NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    captured_at bigint NOT NULL CHECK (captured_at > 0),
    boot_id bigint NOT NULL,
    seq integer NOT NULL,
    catalog_tag text NOT NULL
);

CREATE FUNCTION public.ensure_modulinkr_locations(deployment text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE scope text; reader name; entity text;
BEGIN
    scope := public.ensure_modulinkr_deployment(deployment);
    IF to_regclass(format('%I.node_location_configs',scope)) IS NOT NULL
       AND to_regclass(format('%I.node_locations',scope)) IS NOT NULL
       AND has_table_privilege(session_user,format('%I.node_location_configs',scope),'UPDATE')
       AND has_table_privilege(session_user,format('%I.node_locations',scope),'UPDATE') THEN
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
    EXECUTE format('ALTER TABLE %I.quarantine ADD COLUMN IF NOT EXISTS read_statuses jsonb',scope);
    RETURN scope;
END;
$$;
REVOKE ALL ON FUNCTION public.ensure_modulinkr_locations(text) FROM PUBLIC;

DO $$ DECLARE deployment text; BEGIN
    FOR deployment IN SELECT substring(nspname FROM 4) FROM pg_namespace WHERE nspname ~ '^ml_[0-9a-f]{12}$' LOOP
        PERFORM public.ensure_modulinkr_locations(deployment);
    END LOOP;
    IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='modulinkr') THEN
        GRANT EXECUTE ON FUNCTION public.ensure_modulinkr_locations(text) TO modulinkr;
    END IF;
END $$;

COMMIT;
