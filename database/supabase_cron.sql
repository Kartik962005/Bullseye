-- Bullseye scheduler: two jobs run by Supabase itself (free on every plan).
--
-- Why: Render's free server falls asleep after 15 minutes without a request,
-- and a sleeping server grades nothing, builds nothing and emails nobody.
-- GitHub's free schedules can't prevent that: "every 10 minutes" runs about
-- five times a day. Supabase Cron (pg_cron) fires on time, and pg_net makes the
-- HTTP calls.
--
--   bullseye-keep-awake   Every 10 minutes from 06:30 to 01:20 IST, every day.
--                         While awake, the server does its evening work by
--                         itself, checking every minute.
--   bullseye-daily-tick   Every 10 minutes from 15:35 to 23:25 IST, Monday to
--                         Friday, halfway between the pings. Starts the same
--                         work from outside, in case the server's own loop has
--                         stopped. It only does what is still to be done.
--
-- Why it sleeps at night: Render gives 750 free hours a month and, once they
-- are used up, suspends the server until the 1st. Never sleeping takes 744 in a
-- 31-day month; this schedule takes about 590. The server also starts fresh
-- each morning, with its memory cleared.
--
-- How to set it up (once):
--   1. Save the admin key in the Vault: Supabase dashboard -> Integrations ->
--      Vault -> Secrets -> Add new secret. Name: bullseye_admin_key. Secret:
--      the value of ALERT_ADMIN_KEY from Render's environment settings.
--      Don't type the key into the SQL editor: the editor keeps what you run,
--      and the database logs every script that turns on an extension.
--   2. Paste this whole file into the SQL editor and run it. There is nothing
--      to fill in. Running it again is safe: a job with the same name is
--      replaced. If anything fails, nothing is changed.
--
-- If ALERT_ADMIN_KEY ever changes, edit the Vault secret too. The jobs read it
-- on every call.

-- Stop here if step 1 is missing, or a space or line break came along with the key.
do $$
begin
  if not exists (
    select 1
    from vault.decrypted_secrets
    where name = 'bullseye_admin_key'
      and decrypted_secret <> ''
      and decrypted_secret = btrim(decrypted_secret, E' \t\r\n')
  ) then
    raise exception 'Nothing was changed. First save the admin key in the Vault as bullseye_admin_key, with no space or line break around it.';
  end if;
end $$;

create extension if not exists pg_cron with schema pg_catalog;
create extension if not exists pg_net with schema extensions;

-- 01:00-19:50 UTC = 06:30-01:20 IST. Waking the server takes about a minute, so
-- the first call of the morning gets two.
select cron.schedule(
  'bullseye-keep-awake',
  '*/10 1-19 * * *',
  $$
  select net.http_get(
    url := 'https://ai-trading-backend-jhcl.onrender.com/health',
    timeout_milliseconds := 120000
  );
  $$
);

-- 10:05-17:55 UTC = 15:35-23:25 IST, Monday to Friday. The server answers at
-- once and carries on in the background.
select cron.schedule(
  'bullseye-daily-tick',
  '5-59/10 10-17 * * 1-5',
  $$
  select net.http_post(
    url := 'https://ai-trading-backend-jhcl.onrender.com/api/v1/daily-updates/run-scheduled',
    headers := jsonb_build_object(
      'Content-Type', 'application/json',
      'x-alert-admin-key', (select decrypted_secret from vault.decrypted_secrets where name = 'bullseye_admin_key')
    ),
    body := '{}'::jsonb,
    timeout_milliseconds := 120000
  );
  $$
);

-- Both jobs should be listed, with active = true.
select jobname, schedule, active from cron.job where jobname like 'bullseye-%' order by jobname;

-- ── Checks (run any time, one at a time) ───────────────────────────────────
-- What the server answered, kept for 6 hours. 200 is good; 403 means the key in
-- the Vault is not the one Render has.
--   select created, status_code, timed_out, error_msg, left(content, 60) as answer
--   from net._http_response order by created desc limit 20;
--
-- Run the evening job once now, exactly as scheduled:
--   do $$ begin execute (select command from cron.job where jobname = 'bullseye-daily-tick'); end $$;
--
-- Turn both off:
--   select cron.unschedule('bullseye-keep-awake'), cron.unschedule('bullseye-daily-tick');
