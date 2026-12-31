BEGIN;

SET LOCAL lock_timeout = '2s';

-- Las nuevas instalaciones heredan el índice de la tabla base.
CREATE INDEX IF NOT EXISTS samples_ts_idx ON public.samples (ts);

DO $$ DECLARE scope name; BEGIN
    FOR scope IN SELECT nspname FROM pg_namespace WHERE nspname ~ '^ml_[0-9a-f]{12}$' LOOP
        EXECUTE format('CREATE INDEX IF NOT EXISTS samples_ts_idx ON %I.samples (ts)', scope);
    END LOOP;
END $$;

COMMIT;
