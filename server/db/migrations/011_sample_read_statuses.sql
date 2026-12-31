BEGIN;

-- La plantilla se copia al crear un despliegue. Los estados previos se desconocen.
ALTER TABLE public.samples ADD COLUMN IF NOT EXISTS read_statuses jsonb;

DO $$
DECLARE deployment_schema text;
BEGIN
    FOR deployment_schema IN
        SELECT nspname FROM pg_namespace WHERE nspname ~ '^ml_[0-9a-f]{12}$'
    LOOP
        EXECUTE format('ALTER TABLE %I.samples ADD COLUMN IF NOT EXISTS read_statuses jsonb',
                       deployment_schema);
    END LOOP;
END $$;

COMMIT;
