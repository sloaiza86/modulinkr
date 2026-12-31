BEGIN;
CREATE TABLE public.cloud_resources (
    sample_id uuid PRIMARY KEY, measured_at timestamptz NOT NULL,
    cpu_pct double precision CHECK(cpu_pct BETWEEN 0 AND 100),
    cpu_interval_s double precision CHECK(cpu_interval_s>0),
    memory_total bigint CHECK(memory_total>0), memory_used bigint CHECK(memory_used>=0 AND memory_used<=memory_total),
    disk_total bigint CHECK(disk_total>0), disk_used bigint CHECK(disk_used>=0 AND disk_used<=disk_total),
    CHECK((cpu_pct IS NULL)=(cpu_interval_s IS NULL)),
    CHECK((memory_total IS NULL)=(memory_used IS NULL)),
    CHECK((disk_total IS NULL)=(disk_used IS NULL))
);
CREATE INDEX cloud_resources_measured ON public.cloud_resources(measured_at);
CREATE TABLE public.gateway_resources (LIKE public.cloud_resources INCLUDING ALL);
CREATE TABLE public.node_availability_observations (
    sample_id uuid PRIMARY KEY, observed_at timestamptz NOT NULL, valid_until timestamptz NOT NULL,
    nodes jsonb NOT NULL CHECK(jsonb_typeof(nodes)='array'),
    expected_nodes smallint NOT NULL CHECK(expected_nodes BETWEEN 0 AND 254 AND expected_nodes=jsonb_array_length(nodes)),
    known_nodes smallint NOT NULL CHECK(known_nodes BETWEEN 0 AND expected_nodes),
    available_nodes smallint NOT NULL CHECK(available_nodes BETWEEN 0 AND known_nodes),
    CHECK(valid_until>observed_at AND valid_until<=observed_at+interval '35 seconds')
);
CREATE INDEX node_availability_observed ON public.node_availability_observations(observed_at);
CREATE OR REPLACE FUNCTION ensure_modulinkr_deployment(deployment text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE
    scope text;
    entity text;
    index_name text;
    reader name;
BEGIN
    IF deployment !~ '^[0-9a-f]{12}$' OR deployment='000000000000' THEN
        RAISE EXCEPTION 'Identidad de despliegue inválida';
    END IF;
    scope := 'ml_' || deployment;
    PERFORM pg_advisory_xact_lock(hashtextextended(scope,0));
    IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname=scope) THEN
        IF to_regclass(format('%I.gateway_metrics',scope)) IS NULL THEN
            EXECUTE format('CREATE TABLE %I.gateway_metrics (LIKE public.gateway_metrics INCLUDING ALL)',scope);
            EXECUTE format('GRANT ALL ON %I.gateway_metrics TO %I',scope,session_user);
            FOR reader IN SELECT role_name FROM public.deployment_readers LOOP
                EXECUTE format('GRANT SELECT ON %I.gateway_metrics TO %I',scope,reader);
            END LOOP;
        END IF;
        FOREACH entity IN ARRAY ARRAY['gateway_resources','node_availability_observations'] LOOP
            IF to_regclass(format('%I.%I',scope,entity)) IS NULL THEN
                EXECUTE format('CREATE TABLE %I.%I (LIKE public.%I INCLUDING ALL)',scope,entity,entity);
                EXECUTE format('GRANT ALL ON %I.%I TO %I',scope,entity,session_user);
                FOR reader IN SELECT role_name FROM public.deployment_readers LOOP
                    EXECUTE format('GRANT SELECT ON %I.%I TO %I',scope,entity,reader);
                END LOOP;
            END IF;
        END LOOP;
        RETURN scope;
    END IF;
    EXECUTE format('CREATE SCHEMA %I',scope);
    FOREACH entity IN ARRAY ARRAY['nodes','channels','samples','sample_values','quarantine','node_health','gateway_metrics','gateway_resources','node_availability_observations'] LOOP
        EXECUTE format('CREATE TABLE %I.%I (LIKE public.%I INCLUDING ALL)',scope,entity,entity);
    END LOOP;
    EXECUTE format('ALTER TABLE %I.nodes ADD COLUMN device_uid text',scope);
    EXECUTE format('ALTER TABLE %I.samples ADD COLUMN device_uid text NOT NULL, ADD COLUMN boot_id bigint NOT NULL, ADD COLUMN catalog_tag text NOT NULL',scope);
    EXECUTE format('ALTER TABLE %I.quarantine ADD COLUMN device_uid text, ADD COLUMN boot_id bigint, ADD COLUMN catalog_tag text',scope);
    FOR index_name IN SELECT indexname FROM pg_indexes WHERE schemaname=scope AND tablename='samples' AND indexdef LIKE 'CREATE UNIQUE INDEX%%' AND indexname NOT LIKE '%%pkey' LOOP
        EXECUTE format('DROP INDEX %I.%I',scope,index_name);
    END LOOP;
    EXECUTE format('CREATE UNIQUE INDEX samples_identity_physical ON %I.samples(origin,device_uid,boot_id,ts,seq)',scope);
    EXECUTE format('CREATE TABLE %I.identity_catalogs (device_uid text NOT NULL,tag text NOT NULL,origin smallint NOT NULL,channel_ids bigint[] NOT NULL,catalog_json jsonb NOT NULL,PRIMARY KEY(device_uid,tag))',scope);
    EXECUTE format('CREATE TABLE %I.identity_incidents (kind text NOT NULL,origin smallint NOT NULL,detail text NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),PRIMARY KEY(kind,origin))',scope);
    EXECUTE format('CREATE TABLE %I.identity_catalog_fragments (uid text NOT NULL,tag text NOT NULL,idx integer NOT NULL,total integer NOT NULL,data bytea NOT NULL,PRIMARY KEY(uid,tag,idx))',scope);
    EXECUTE format('ALTER TABLE %I.channels ADD FOREIGN KEY(node_id) REFERENCES %I.nodes(node_id)',scope,scope);
    EXECUTE format('ALTER TABLE %I.samples ADD FOREIGN KEY(origin) REFERENCES %I.nodes(node_id)',scope,scope);
    EXECUTE format('ALTER TABLE %I.sample_values ADD FOREIGN KEY(sample_id) REFERENCES %I.samples(sample_id), ADD FOREIGN KEY(channel_id) REFERENCES %I.channels(channel_id)',scope,scope,scope);
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO %I',scope,session_user);
    EXECUTE format('GRANT ALL ON ALL TABLES IN SCHEMA %I TO %I',scope,session_user);
    EXECUTE format('GRANT ALL ON ALL SEQUENCES IN SCHEMA %I TO %I',scope,session_user);
    FOR reader IN SELECT role_name FROM public.deployment_readers LOOP
        EXECUTE format('GRANT USAGE ON SCHEMA %I TO %I',scope,reader);
        EXECUTE format('GRANT SELECT ON ALL TABLES IN SCHEMA %I TO %I',scope,reader);
        EXECUTE format('GRANT DELETE ON %I.quarantine TO %I',scope,reader);
    END LOOP;
    RETURN scope;
END;
$$;

DO $$ DECLARE deployment text; reader name; BEGIN
    FOR reader IN SELECT role_name FROM public.deployment_readers LOOP
        EXECUTE format('GRANT SELECT ON public.cloud_resources TO %I',reader);
    END LOOP;
    FOR deployment IN SELECT substring(nspname FROM 4) FROM pg_namespace WHERE nspname ~ '^ml_[0-9a-f]{12}$' LOOP
        PERFORM public.ensure_modulinkr_deployment(deployment);
    END LOOP;
END $$;
COMMIT;
