create index if not exists schools_support_revoked_by_idx
  on public.schools (support_revoked_by) where support_revoked_by is not null;
