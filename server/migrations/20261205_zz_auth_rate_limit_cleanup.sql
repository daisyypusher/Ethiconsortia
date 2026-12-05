CREATE INDEX IF NOT EXISTS auth_rate_limits_updated_at_idx
  ON public.auth_rate_limits (updated_at);
