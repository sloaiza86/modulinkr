BEGIN;

CREATE OR REPLACE FUNCTION public.ensure_modulinkr_assignments(deployment text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE scope text; reader name;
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
    FOR reader IN SELECT role_name FROM public.deployment_readers JOIN pg_roles ON rolname = role_name LOOP
        IF NOT has_table_privilege(reader,format('%I.identity_node_replacements',scope),'SELECT') THEN
            EXECUTE format('GRANT SELECT ON %I.identity_node_replacements TO %I',scope,reader);
        END IF;
    END LOOP;
    RETURN scope;
END;
$$;

DO $$ DECLARE deployment text; BEGIN
    FOR deployment IN SELECT substring(nspname FROM 4) FROM pg_namespace WHERE nspname ~ '^ml_[0-9a-f]{12}$' LOOP
        PERFORM public.ensure_modulinkr_assignments(deployment);
    END LOOP;
END $$;

COMMIT;
