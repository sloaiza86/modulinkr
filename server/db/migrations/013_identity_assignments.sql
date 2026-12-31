BEGIN;

CREATE TABLE public.identity_assignment_changes (
    operation_id text PRIMARY KEY CHECK (operation_id ~ '^[0-9a-f]{32}$'),
    device_uid text NOT NULL CHECK (device_uid ~ '^[0-9a-f]{12}$'),
    previous_origin smallint NOT NULL CHECK (previous_origin BETWEEN 1 AND 254),
    origin smallint NOT NULL CHECK (origin BETWEEN 1 AND 254),
    boot_id bigint NOT NULL CHECK (boot_id BETWEEN 1 AND 4294967295),
    catalog_tag text NOT NULL CHECK (catalog_tag ~ '^[0-9a-f]{16}$'),
    payload_digest text NOT NULL CHECK (payload_digest ~ '^[0-9a-f]{64}$'),
    committed_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (device_uid, boot_id),
    CHECK (previous_origin <> origin)
);

CREATE FUNCTION public.ensure_modulinkr_assignments(deployment text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE scope text;
BEGIN
    scope := public.ensure_modulinkr_locations(deployment);
    IF to_regclass(format('%I.identity_assignment_changes',scope)) IS NULL THEN
        EXECUTE format('CREATE TABLE %I.identity_assignment_changes (LIKE public.identity_assignment_changes INCLUDING ALL)',scope);
    END IF;
    IF NOT has_table_privilege(session_user,format('%I.identity_assignment_changes',scope),'INSERT') THEN
        EXECUTE format('GRANT SELECT,INSERT ON %I.identity_assignment_changes TO %I',scope,session_user);
    END IF;
    RETURN scope;
END;
$$;
REVOKE ALL ON FUNCTION public.ensure_modulinkr_assignments(text) FROM PUBLIC;

DO $$ DECLARE deployment text; app_role name; BEGIN
    FOR deployment IN SELECT substring(nspname FROM 4) FROM pg_namespace WHERE nspname ~ '^ml_[0-9a-f]{12}$' LOOP
        PERFORM public.ensure_modulinkr_assignments(deployment);
    END LOOP;
    FOR app_role IN
        SELECT r.rolname FROM pg_proc p, LATERAL aclexplode(p.proacl) a
        JOIN pg_roles r ON r.oid=a.grantee
        WHERE p.oid='public.ensure_modulinkr_locations(text)'::regprocedure AND a.privilege_type='EXECUTE'
    LOOP
        EXECUTE format('GRANT EXECUTE ON FUNCTION public.ensure_modulinkr_assignments(text) TO %I',app_role);
    END LOOP;
END $$;

COMMIT;
