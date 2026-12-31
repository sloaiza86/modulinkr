BEGIN;

-- Se conserva la identidad desconocida de las filas anteriores. La asignación actual
-- de una dirección no permite deducir quién envió un evento antiguo.
DO $migration$
DECLARE
    scope text;
    old_index text;
BEGIN
    FOR scope IN SELECT schemaname FROM pg_tables
        WHERE tablename='node_health' AND (schemaname='public' OR schemaname ~ '^ml_[0-9a-f]{12}$')
    LOOP
        EXECUTE format($sql$ALTER TABLE %I.node_health
            ADD COLUMN IF NOT EXISTS device_uid text CHECK (device_uid ~ '^[0-9a-f]{12}$' AND device_uid <> '000000000000'),
            ADD COLUMN IF NOT EXISTS boot_id bigint CHECK (boot_id BETWEEN 1 AND 4294967295),
            ADD COLUMN IF NOT EXISTS assignment_id text CHECK (assignment_id ~ '^[0-9a-f]{32}$')$sql$, scope);
        -- LIKE INCLUDING ALL genera nombres distintos para los índices de cada despliegue.
        FOR old_index IN SELECT indexname FROM pg_indexes WHERE schemaname=scope AND tablename='node_health'
            AND indexdef LIKE 'CREATE UNIQUE INDEX % (node_id, boots, probes, reinits, resets, reboots)'
        LOOP
            EXECUTE format('DROP INDEX %I.%I',scope,old_index);
        END LOOP;
        IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname=scope AND tablename='node_health'
                       AND indexdef LIKE 'CREATE UNIQUE INDEX % (node_id, device_uid, boot_id, COALESCE(%') THEN
            EXECUTE format($sql$CREATE UNIQUE INDEX node_health_physical_event ON %I.node_health
                (node_id,device_uid,boot_id,COALESCE(assignment_id,''),boots,probes,reinits,resets,reboots)$sql$, scope);
        END IF;
    END LOOP;
END $migration$;

COMMIT;
