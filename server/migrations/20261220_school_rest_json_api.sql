-- Add the per-school REST/JSON API endpoint configuration.
-- API credentials remain encrypted in credentials_ciphertext; api_config contains
-- endpoint and request metadata only.
ALTER TABLE public.school_integrations
  ADD COLUMN IF NOT EXISTS api_config jsonb;

COMMENT ON COLUMN public.school_integrations.api_config IS
  'REST/JSON endpoint paths, HTTP methods, and identifier request parameter. Never store credentials here.';
