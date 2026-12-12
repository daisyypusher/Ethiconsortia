-- Separate reversible support revocation from transient connection health.
alter table public.schools
  add column if not exists support_revoked_at timestamptz,
  add column if not exists support_revoked_by bigint references public.platform_managers(manager_id) on delete set null;

alter table public.school_integrations
  add column if not exists health_status text not null default 'unknown',
  add column if not exists health_checked_at timestamptz,
  add column if not exists health_error_code text;

do $$
begin
  if not exists (
    select 1 from pg_constraint
    where conname='school_integrations_health_status_check'
      and conrelid='public.school_integrations'::regclass
  ) then
    alter table public.school_integrations
      add constraint school_integrations_health_status_check
      check (health_status in ('unknown','healthy','unhealthy'));
  end if;
end $$;

create index if not exists school_support_revocation_idx
  on public.schools (support_revoked_at) where support_revoked_at is not null;
create index if not exists school_integration_health_idx
  on public.school_integrations (health_status, health_checked_at);
