-- z226 (2026-12-18): the app only reads bot_trades (its writers are no-ops since
-- z160); the runner writes with the service key. Applied as migration
-- bot_trades_read_only_z226 on the BOT project.
drop policy if exists bot_trades_anon_rw on public.bot_trades;
drop policy if exists bot_trades_anon_read on public.bot_trades;
create policy bot_trades_anon_read on public.bot_trades for select to anon, authenticated using (true);
