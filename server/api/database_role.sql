BEGIN;
DO $$
BEGIN
    IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='modulinkr-api') THEN
        CREATE ROLE "modulinkr-api" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='modulinkr-api' AND
              (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls))
       OR EXISTS(SELECT 1 FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname='modulinkr-api')) THEN
        RAISE EXCEPTION 'api_role_excessive_privileges';
    END IF;
END $$;
INSERT INTO public.deployment_readers(role_name) VALUES('modulinkr-api') ON CONFLICT DO NOTHING;
GRANT USAGE ON SCHEMA public TO "modulinkr-api";
GRANT SELECT ON public.cloud_resources, public.system_health, public.server_availability_observations TO "modulinkr-api";
SELECT set_config('modulinkr.api_database', current_database(), false);
DO $$
DECLARE scope name;
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO "modulinkr-api"',current_setting('modulinkr.api_database'));
    IF to_regclass('modulinkr_configuration.node_activation_changes') IS NOT NULL THEN
        GRANT USAGE ON SCHEMA modulinkr_configuration TO "modulinkr-api";
        GRANT SELECT ON modulinkr_configuration.node_activation_changes TO "modulinkr-api";
        GRANT EXECUTE ON FUNCTION modulinkr_configuration.set_node_active(text,integer,text,text,boolean)
            TO "modulinkr-api";
    END IF;
    IF to_regclass('modulinkr_configuration.node_config_revisions') IS NOT NULL THEN
        GRANT USAGE ON SCHEMA modulinkr_configuration TO "modulinkr-api";
        GRANT SELECT, INSERT ON modulinkr_configuration.node_config_revisions TO "modulinkr-api";
    END IF;
    FOR scope IN SELECT nspname FROM pg_namespace WHERE nspname ~ '^ml_[0-9a-f]{12}$' LOOP
        EXECUTE format('GRANT USAGE ON SCHEMA %I TO "modulinkr-api"',scope);
        EXECUTE format('GRANT SELECT ON ALL TABLES IN SCHEMA %I TO "modulinkr-api"',scope);
        EXECUTE format('GRANT DELETE ON %I.quarantine TO "modulinkr-api"',scope);
        IF has_table_privilege('modulinkr-api',format('%I.samples',scope),'DELETE')
           OR has_table_privilege('modulinkr-api',format('%I.sample_values',scope),'INSERT,UPDATE,DELETE') THEN
            RAISE EXCEPTION 'api_role_excessive_data_permissions';
        END IF;
    END LOOP;
END $$;
COMMIT;
