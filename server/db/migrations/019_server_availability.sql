BEGIN;

-- El monitor observa los servicios del Servidor para todos los despliegues.
CREATE TABLE IF NOT EXISTS public.server_availability_observations (
    observed_at timestamptz PRIMARY KEY,
    available boolean
);

-- Se mantienen los permisos de lectura e inserción de las demás muestras del Servidor.
DO $$
DECLARE permission record;
BEGIN
    FOR permission IN
        SELECT DISTINCT roles.rolname, acl.privilege_type
        FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) acl
        JOIN pg_roles roles ON roles.oid = acl.grantee
        WHERE c.oid = 'public.cloud_resources'::regclass
          AND acl.privilege_type IN ('SELECT', 'INSERT')
    LOOP
        EXECUTE format('GRANT %s ON public.server_availability_observations TO %I',
                       permission.privilege_type, permission.rolname);
    END LOOP;
END $$;

COMMIT;
