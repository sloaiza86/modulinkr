BEGIN;

CREATE SCHEMA IF NOT EXISTS modulinkr_configuration;

CREATE TABLE IF NOT EXISTS modulinkr_configuration.node_config_revisions (
    deployment_id text NOT NULL CHECK (deployment_id ~ '^[0-9a-f]{12}$' AND deployment_id <> '000000000000'),
    node_id smallint NOT NULL CHECK (node_id BETWEEN 1 AND 254),
    revision bigint NOT NULL CHECK (revision > 0),
    device_uid text NOT NULL CHECK (device_uid ~ '^[0-9a-f]{12}$' AND device_uid <> '000000000000'),
    operation_id text NOT NULL CHECK (operation_id ~ '^[0-9a-f]{32}$'),
    schema_version text NOT NULL,
    configuration_hash text NOT NULL CHECK (configuration_hash ~ '^[0-9a-f]{64}$'),
    configuration_redacted jsonb NOT NULL CHECK (jsonb_typeof(configuration_redacted) = 'object'),
    configuration_encrypted bytea NOT NULL,
    request_mac bytea NOT NULL CHECK (octet_length(request_mac) = 32),
    credentials_complete boolean NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (deployment_id, node_id, revision),
    UNIQUE (deployment_id, operation_id)
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'modulinkr-api') THEN
        GRANT USAGE ON SCHEMA modulinkr_configuration TO "modulinkr-api";
        GRANT SELECT, INSERT ON modulinkr_configuration.node_config_revisions TO "modulinkr-api";
    END IF;
END $$;

COMMIT;
