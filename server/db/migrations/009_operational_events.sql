BEGIN;

CREATE TABLE public.operational_events (
    event_id text PRIMARY KEY CHECK (event_id ~ '^[0-9a-f]{32}$'),
    occurred_at timestamptz NOT NULL,
    observed_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    origin smallint NOT NULL CHECK (origin BETWEEN 1 AND 255),
    device_uid text CHECK (device_uid IS NULL OR device_uid ~ '^[0-9a-f]{12}$'),
    code text NOT NULL,
    level text NOT NULL CHECK (level IN ('info', 'warning', 'error', 'debug')),
    source text NOT NULL,
    data jsonb NOT NULL CHECK (jsonb_typeof(data) = 'object')
);
CREATE INDEX operational_events_time ON public.operational_events(occurred_at DESC,event_id DESC);
CREATE INDEX operational_events_device ON public.operational_events(device_uid,occurred_at DESC,event_id DESC);
CREATE INDEX operational_events_action ON public.operational_events((data->>'action_key'),occurred_at DESC,event_id DESC);

CREATE FUNCTION public.ensure_modulinkr_events(deployment text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE
    scope text;
    reader name;
BEGIN
    scope := public.ensure_modulinkr_deployment(deployment);
    IF to_regclass(format('%I.operational_events',scope)) IS NULL THEN
        EXECUTE format('CREATE TABLE %I.operational_events (LIKE public.operational_events INCLUDING ALL)',scope);
    END IF;
    EXECUTE format('GRANT SELECT,INSERT ON %I.operational_events TO %I',scope,session_user);
    FOR reader IN SELECT role_name FROM public.deployment_readers LOOP
        EXECUTE format('GRANT SELECT ON %I.operational_events TO %I',scope,reader);
    END LOOP;
    RETURN scope;
END;
$$;
REVOKE ALL ON FUNCTION public.ensure_modulinkr_events(text) FROM PUBLIC;

DO $$ DECLARE deployment text; BEGIN
    FOR deployment IN SELECT substring(nspname FROM 4) FROM pg_namespace WHERE nspname ~ '^ml_[0-9a-f]{12}$' LOOP
        PERFORM public.ensure_modulinkr_events(deployment);
    END LOOP;
END $$;

COMMIT;
