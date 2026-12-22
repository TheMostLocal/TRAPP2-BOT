-- ============================================================
--  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
--  >>> FILE PATH:   supabase/write_grants_z241.sql
--
--  z241 (2026-12-22) - WRITE LOCK for the BOT project (otajlsyfgggbumniugyy). Applied as migration
--  write_grants_lock_z241. Safe to re-run. Build order #19 (TRAPP2-FIRM STATUS §1r entry 10).
--
--  Row-level security already lets anon / authenticated only READ bot_trades, bot_state and bot_equity (z226: the
--  app's trade writers are no-ops since z160; the runner writes with the service key, which bypasses RLS). The grants
--  underneath still let anon / authenticated insert, update, delete and TRUNCATE them (RLS does not cover TRUNCATE).
--  Now no table here grants anon / authenticated any write, and tables postgres creates from now on give them read
--  only. The bot's permanent record stays in this repo (data/, git history); Supabase is its mirror.
--  public.integrity_selfcheck() (service key only) lists anything that undoes this - same checks as the PORT +
--  ANALYTICS project's (TRAPP2-ANALYTICS supabase/keep_forever.sql), with no browser writes allowed here at all.
-- ============================================================
do $$
declare t record;
begin
  for t in select c.relname from pg_catalog.pg_class c
           where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p') loop
    execute format('revoke insert, update, delete, truncate, references, trigger on table public.%I from anon, authenticated', t.relname);
  end loop;
end $$;
alter default privileges for role postgres in schema public
  revoke insert, update, delete, truncate, references, trigger on tables from anon, authenticated;

create or replace function public.integrity_selfcheck() returns jsonb
language plpgsql stable set search_path = '' as $$
declare
  probs text[] := array[]::text[];
  r record;
  w text;
  p text;
begin
  for r in select c.oid, c.relname, c.relrowsecurity from pg_catalog.pg_class c
           where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p') order by c.relname loop
    if not r.relrowsecurity then
      probs := probs || format('RLS off: %s', r.relname);
    end if;
    foreach w in array array['anon', 'authenticated'] loop
      foreach p in array array['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE'] loop
        if has_table_privilege(w, r.oid, p) then
          probs := probs || format('%s may %s %s', w, p, r.relname);
        end if;
      end loop;
    end loop;
  end loop;
  for r in select pol.schemaname, pol.tablename, pol.policyname, pol.cmd from pg_catalog.pg_policies pol
           where pol.schemaname in ('public', 'storage') and pol.cmd in ('INSERT', 'UPDATE', 'DELETE', 'ALL')
             and pol.roles && array['anon', 'authenticated', 'public']::name[] order by 1, 2, 3 loop
    probs := probs || format('write policy %s on %s.%s (%s)', r.policyname, r.schemaname, r.tablename, r.cmd);
  end loop;
  for r in select f.proname from pg_catalog.pg_proc f
           where f.pronamespace = 'public'::regnamespace and f.prosecdef
             and (has_function_privilege('anon', f.oid, 'execute') or has_function_privilege('authenticated', f.oid, 'execute'))
           order by 1 loop
    probs := probs || format('SECURITY DEFINER function %s callable by anon / authenticated', r.proname);
  end loop;
  for r in select c.relname from pg_catalog.pg_class c
           where c.relnamespace = 'public'::regnamespace and c.relkind in ('v', 'm')
             and not coalesce(c.reloptions && array['security_invoker=true', 'security_invoker=on', 'security_invoker=1'], false)
             and has_table_privilege('anon', c.oid, 'SELECT') order by 1 loop
    probs := probs || format('view %s runs as its owner and anon can read it', r.relname);
  end loop;
  return jsonb_build_object('ok', cardinality(probs) = 0, 'problems', to_jsonb(probs), 'build', 'z241', 'checkedAt', now());
end $$;
revoke all on function public.integrity_selfcheck() from public, anon, authenticated;
grant execute on function public.integrity_selfcheck() to service_role;
