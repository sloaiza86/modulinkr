import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const { PGlite } = require(process.env.MODULINKR_TEST_PGLITE)
const pg = new PGlite()
try {
  await pg.exec(`
    CREATE TABLE public.deployment_readers(role_name name PRIMARY KEY);
    CREATE ROLE events_reader;
    INSERT INTO public.deployment_readers VALUES('events_reader');
    CREATE FUNCTION public.ensure_modulinkr_deployment(deployment text) RETURNS text
    LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
    DECLARE scope text;
    BEGIN
      IF deployment !~ '^[0-9a-f]{12}$' OR deployment='000000000000' THEN RAISE EXCEPTION 'Identidad inválida'; END IF;
      scope := 'ml_' || deployment;
      EXECUTE format('CREATE SCHEMA IF NOT EXISTS %I',scope);
      EXECUTE format('GRANT USAGE ON SCHEMA %I TO events_reader',scope);
      RETURN scope;
    END $$;
    SELECT public.ensure_modulinkr_deployment('000000000007');
  `)
  await pg.exec(await readFile(new URL('../../db/migrations/009_operational_events.sql', import.meta.url), 'utf8'))
  for (const deployment of ['000000000007', '000000000008']) {
    await pg.query('SELECT public.ensure_modulinkr_events($1)', [deployment])
    await pg.query('SELECT public.ensure_modulinkr_events($1)', [deployment])
    const { rows } = await pg.query('SELECT has_table_privilege($1,$2,$3) AS permitted', ['events_reader', `ml_${deployment}.operational_events`, 'SELECT'])
    assert.equal(rows[0].permitted, true)
  }
  const insert = `INSERT INTO ml_000000000007.operational_events(event_id,occurred_at,observed_at,origin,device_uid,code,level,source,data)
    VALUES($1,to_timestamp(2000000000),to_timestamp(2000000002),7,'000000000007','write.state','info','operation',$2::jsonb)
    ON CONFLICT(event_id) DO NOTHING`
  for (let replay = 0; replay < 2; replay++) await pg.query(insert, ['1'.repeat(32), JSON.stringify({ action_key: 'reset', state: 'done' })])
  assert.equal((await pg.query('SELECT count(*)::int AS count FROM ml_000000000007.operational_events')).rows[0].count, 1)
  assert.equal((await pg.query('SELECT count(*)::int AS count FROM ml_000000000008.operational_events')).rows[0].count, 0)
  await pg.exec('SET ROLE events_reader')
  assert.equal((await pg.query('SELECT data->>\'state\' AS state FROM ml_000000000007.operational_events')).rows[0].state, 'done')
  await assert.rejects(pg.query('DELETE FROM ml_000000000007.operational_events'))
  await pg.exec('RESET ROLE')
  await assert.rejects(pg.query('SELECT public.ensure_modulinkr_events($1)', ['invalid']))
  console.log('PostgreSQL temporal: creación y repetición por despliegue, aislamiento, deduplicación y lectura sin borrado correctos. Delegado de despliegue simulado.')
} finally {
  await pg.close()
}
