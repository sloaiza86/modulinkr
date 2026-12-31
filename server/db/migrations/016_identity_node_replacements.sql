BEGIN;

CREATE TABLE public.identity_node_replacements (
    replacement_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    origin smallint NOT NULL CHECK (origin BETWEEN 1 AND 254),
    retired_uid text NOT NULL CHECK (retired_uid ~ '^[0-9a-f]{12}$' AND retired_uid <> '000000000000'),
    replacement_uid text NOT NULL CHECK (replacement_uid ~ '^[0-9a-f]{12}$' AND replacement_uid <> '000000000000'),
    cutoff_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (retired_uid <> replacement_uid)
);
CREATE INDEX identity_node_replacements_origin_cutoff_idx
    ON public.identity_node_replacements (origin, cutoff_at DESC, replacement_id DESC);

CREATE OR REPLACE FUNCTION public.ensure_modulinkr_assignments(deployment text) RETURNS text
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
    IF to_regclass(format('%I.identity_node_replacements',scope)) IS NULL THEN
        EXECUTE format('CREATE TABLE %I.identity_node_replacements (LIKE public.identity_node_replacements INCLUDING ALL)',scope);
    END IF;
    IF NOT has_table_privilege(session_user,format('%I.identity_node_replacements',scope),'INSERT') THEN
        EXECUTE format('GRANT SELECT,INSERT ON %I.identity_node_replacements TO %I',scope,session_user);
    END IF;
    RETURN scope;
END;
$$;

DO $$ DECLARE deployment text; BEGIN
    FOR deployment IN SELECT substring(nspname FROM 4) FROM pg_namespace WHERE nspname ~ '^ml_[0-9a-f]{12}$' LOOP
        PERFORM public.ensure_modulinkr_assignments(deployment);
    END LOOP;
END $$;

COMMIT;
