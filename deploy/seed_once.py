import time,os,pathlib
import psycopg2
for attempt in range(120):
 try:
  c=psycopg2.connect('');c.autocommit=True
  with c.cursor() as q:
   q.execute("SELECT count(*) FROM pipe_device WHERE is_delete=FALSE");devices=q.fetchone()[0]
   q.execute("SELECT count(*) FROM sys_user WHERE user_name='admin'");users=q.fetchone()[0]
   if devices<33 or users<1: c.close();time.sleep(3);continue
   q.execute("SELECT pg_advisory_lock(202610071)")
   q.execute("CREATE TABLE IF NOT EXISTS deployment_seed_marker (version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT now())")
   q.execute("SELECT 1 FROM deployment_seed_marker WHERE version=%s",('a05-full-20261007.1',))
   if q.fetchone(): print('Original A05 demo history already imported; keeping current data.');break
   q.execute(pathlib.Path('/app/seed.sql').read_text(encoding='utf-8-sig'))
   q.execute("INSERT INTO deployment_seed_marker(version) VALUES (%s)",('a05-full-20261007.1',))
   print('Original A05 demo history imported once.');break
 except psycopg2.Error as e:
  if attempt>5: print(type(e).__name__,str(e).splitlines()[0],flush=True)
  time.sleep(3)
else: raise SystemExit('A05 seed initialization timed out')
