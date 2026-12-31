BEGIN;

DO $$
DECLARE scope text; replacement_table regclass;
BEGIN
    FOR scope IN SELECT nspname FROM pg_namespace
        WHERE nspname = 'public' OR nspname ~ '^ml_[0-9a-f]{12}$'
    LOOP
        replacement_table := to_regclass(format('%I.identity_node_replacements',scope));
        IF replacement_table IS NULL THEN
            CONTINUE;
        END IF;
        EXECUTE format('ALTER TABLE %s ADD COLUMN IF NOT EXISTS operation_id text,
            ADD COLUMN IF NOT EXISTS catalog_digest text',replacement_table);
        IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid=replacement_table
                       AND conname='identity_node_replacements_receipt_pair') THEN
            EXECUTE format($ddl$ALTER TABLE %s
                ADD CONSTRAINT identity_node_replacements_receipt_pair CHECK (
                    (operation_id IS NULL AND catalog_digest IS NULL) OR
                    (operation_id IS NOT NULL AND catalog_digest IS NOT NULL AND
                     operation_id ~ '^[0-9a-f]{32}$' AND catalog_digest ~ '^[0-9a-f]{64}$')),
                ADD CONSTRAINT identity_node_replacements_operation_id_key UNIQUE (operation_id)$ddl$,
                replacement_table);
        END IF;
    END LOOP;
END;
$$;

CREATE OR REPLACE FUNCTION public.ensure_modulinkr_assignments(deployment text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE scope text; reader name; replacement_table text;
BEGIN
    scope := public.ensure_modulinkr_locations(deployment);
    IF to_regclass(format('%I.identity_assignment_changes',scope)) IS NULL THEN
        EXECUTE format('CREATE TABLE %I.identity_assignment_changes (LIKE public.identity_assignment_changes INCLUDING ALL)',scope);
    END IF;
    IF NOT has_table_privilege(session_user,format('%I.identity_assignment_changes',scope),'INSERT') THEN
        EXECUTE format('GRANT SELECT,INSERT ON %I.identity_assignment_changes TO %I',scope,session_user);
    END IF;
    replacement_table := format('%I.identity_node_replacements',scope);
    IF to_regclass(replacement_table) IS NULL THEN
        EXECUTE format('CREATE TABLE %s (LIKE public.identity_node_replacements INCLUDING ALL)',replacement_table);
    END IF;
    IF NOT has_table_privilege(session_user,replacement_table,'INSERT') THEN
        EXECUTE format('GRANT SELECT,INSERT ON %s TO %I',replacement_table,session_user);
    END IF;
    IF NOT has_column_privilege(session_user,replacement_table,'operation_id','UPDATE') THEN
        EXECUTE format('GRANT UPDATE (operation_id,catalog_digest) ON %s TO %I',replacement_table,session_user);
    END IF;
    FOR reader IN SELECT role_name FROM public.deployment_readers JOIN pg_roles ON rolname = role_name LOOP
        IF NOT has_table_privilege(reader,replacement_table,'SELECT') THEN
            EXECUTE format('GRANT SELECT ON %s TO %I',replacement_table,reader);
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
