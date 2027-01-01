-- Se ejecuta dentro de la transacción de aprovisionamiento, después de crear el despliegue.
CREATE SCHEMA IF NOT EXISTS modulinkr_mcp;
REVOKE ALL ON SCHEMA modulinkr_mcp FROM PUBLIC;
CREATE TABLE IF NOT EXISTS modulinkr_mcp.service (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    deployment text UNIQUE NOT NULL CHECK (deployment ~ '^[0-9a-f]{12}$' AND deployment <> '000000000000'),
    issuer text NOT NULL CHECK (issuer ~ '^https://[^/]+/realms/[a-zA-Z0-9._-]+$'),
    resource text NOT NULL CHECK (resource ~ '^https://[^/]+/mcp$'),
    enabled boolean NOT NULL DEFAULT false
);
ALTER TABLE modulinkr_mcp.service ADD COLUMN IF NOT EXISTS viewer_origin text;
CREATE TABLE IF NOT EXISTS modulinkr_mcp.clients (
    client_id text PRIMARY KEY CHECK (client_id ~ '^mcp_[0-9a-f]{24}$'),
    deployment text NOT NULL REFERENCES modulinkr_mcp.service(deployment),
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 64),
    oauth_client_id text NOT NULL,
    subject text NOT NULL,
    read_points text[] NOT NULL CHECK (cardinality(read_points) <= 256),
    write_points text[] NOT NULL DEFAULT '{}' CHECK (cardinality(write_points) <= 256),
    allow_history boolean NOT NULL DEFAULT false,
    created_at bigint NOT NULL,
    CHECK (cardinality(read_points) + cardinality(write_points) > 0),
    CHECK (NOT allow_history OR cardinality(read_points) > 0),
    UNIQUE (deployment, oauth_client_id, subject)
);

-- La actividad se elimina con la concesión. El servicio MCP no puede modificar sus permisos.
CREATE TABLE IF NOT EXISTS modulinkr_mcp.activity (
    client_id text PRIMARY KEY REFERENCES modulinkr_mcp.clients(client_id) ON DELETE CASCADE,
    last_used_at bigint NOT NULL CHECK (last_used_at > 0)
);

-- La identidad del cliente es propia de una concesión. Una nueva alta nunca hereda su cola.
CREATE TABLE IF NOT EXISTS modulinkr_mcp.commands (
    command_id text PRIMARY KEY CHECK (command_id ~ '^[0-9a-f]{32}$'),
    client_id text NOT NULL REFERENCES modulinkr_mcp.clients(client_id) ON DELETE CASCADE,
    request_id text NOT NULL CHECK (request_id ~ '^[a-zA-Z0-9_-]{1,64}$'),
    point_key text NOT NULL CHECK (point_key ~ '^[0-9a-f]{32}$'),
    origin smallint NOT NULL CHECK (origin BETWEEN 1 AND 254),
    value jsonb NOT NULL CHECK (jsonb_typeof(value) IN ('number','boolean','array')),
    expires_at bigint NOT NULL CHECK (expires_at BETWEEN 1 AND 4294967295),
    created_at bigint NOT NULL DEFAULT floor(extract(epoch FROM now())),
    updated_at bigint NOT NULL DEFAULT floor(extract(epoch FROM now())),
    state text NOT NULL DEFAULT 'pending' CHECK (state IN
        ('pending','claimed','queued','confirmed','verified','expired','rejected','error','uncertain')),
    UNIQUE (client_id,request_id)
);
CREATE INDEX IF NOT EXISTS command_times ON modulinkr_mcp.commands(created_at);
CREATE INDEX IF NOT EXISTS command_active ON modulinkr_mcp.commands(origin,expires_at)
    WHERE state IN ('pending','claimed','queued');

DO $$
DECLARE
    target text := current_setting('modulinkr.mcp_deployment');
    issuer_url text := current_setting('modulinkr.mcp_issuer');
    resource_url text := current_setting('modulinkr.mcp_resource');
    scope text := 'ml_' || target;
    entity text;
BEGIN
    INSERT INTO modulinkr_mcp.service(deployment,issuer,resource) VALUES(target,issuer_url,resource_url)
        ON CONFLICT (singleton) DO NOTHING;
    IF NOT EXISTS (SELECT FROM modulinkr_mcp.service
                   WHERE deployment=target AND issuer=issuer_url AND resource=resource_url) THEN
        RAISE EXCEPTION 'mcp_configuration_mismatch';
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='modulinkr-mcp') THEN
        CREATE ROLE "modulinkr-mcp" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname='modulinkr-mcp'
               AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR NOT rolcanlogin))
       OR EXISTS (SELECT FROM pg_auth_members WHERE member='modulinkr-mcp'::regrole)
       OR EXISTS (SELECT FROM public.deployment_readers WHERE role_name='modulinkr-mcp') THEN
        RAISE EXCEPTION 'mcp_role_invalid';
    END IF;
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO "modulinkr-mcp"',current_database());
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO "modulinkr-mcp"',scope);
    FOREACH entity IN ARRAY ARRAY['nodes','node_location_configs','identity_catalogs',
                                   'identity_incidents','samples','sample_values'] LOOP
        EXECUTE format('GRANT SELECT ON %I.%I TO "modulinkr-mcp"',scope,entity);
    END LOOP;
    EXECUTE format('GRANT SELECT (observed_at,valid_until,sample_id,nodes) ON %I.node_availability_observations TO "modulinkr-mcp"',scope);
    IF EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
               WHERE (n.nspname=scope OR n.nspname='modulinkr_mcp') AND c.relkind IN ('r','p')
               AND has_table_privilege('modulinkr-mcp',c.oid,'INSERT,UPDATE,DELETE,TRUNCATE')) THEN
        RAISE EXCEPTION 'mcp_write_privilege';
    END IF;
END $$;
ALTER ROLE "modulinkr-mcp" SET default_transaction_read_only = on;
GRANT USAGE ON SCHEMA modulinkr_mcp TO "modulinkr-mcp", "modulinkr-api";
GRANT SELECT ON modulinkr_mcp.service, modulinkr_mcp.clients TO "modulinkr-mcp", "modulinkr-api";
GRANT UPDATE (enabled,viewer_origin) ON modulinkr_mcp.service TO "modulinkr-api";
GRANT INSERT, DELETE ON modulinkr_mcp.clients TO "modulinkr-api";
GRANT SELECT ON modulinkr_mcp.activity TO "modulinkr-mcp", "modulinkr-api";
GRANT INSERT (client_id,last_used_at), UPDATE (last_used_at) ON modulinkr_mcp.activity TO "modulinkr-mcp";
GRANT SELECT ON modulinkr_mcp.commands TO "modulinkr-mcp", "modulinkr-api";
GRANT INSERT (command_id,client_id,request_id,point_key,origin,value,expires_at)
    ON modulinkr_mcp.commands TO "modulinkr-mcp";
GRANT UPDATE (state,updated_at), DELETE ON modulinkr_mcp.commands TO "modulinkr-api";
