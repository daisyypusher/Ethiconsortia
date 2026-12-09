-- School integration settings are separate from community accounts and content.
ALTER TABLE public.school_registration_requests
  ADD COLUMN IF NOT EXISTS school_id bigint REFERENCES public.schools(school_id);

CREATE TABLE IF NOT EXISTS public.school_integrations (
  integration_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  registration_id bigint NOT NULL UNIQUE REFERENCES public.school_registration_requests(registration_id) ON DELETE CASCADE,
  school_id bigint NOT NULL REFERENCES public.schools(school_id) ON DELETE CASCADE,
  connection_method text NOT NULL DEFAULT 'database'
    CHECK (connection_method IN ('database','api','agent')),
  database_engine text NOT NULL
    CHECK (database_engine IN ('postgresql','mysql','sqlserver','oracle','other')),
  host text NOT NULL,
  port integer NOT NULL CHECK (port BETWEEN 1 AND 65535),
  database_name text NOT NULL,
  schema_name text NOT NULL DEFAULT '',
  credentials_ciphertext text NOT NULL,
  read_only_confirmed boolean NOT NULL DEFAULT false,
  schema_mapping jsonb,
  status text NOT NULL DEFAULT 'draft'
    CHECK (status IN ('draft','tested','pending_review','active','failed','disabled')),
  last_test_status text NOT NULL DEFAULT 'not_tested'
    CHECK (last_test_status IN ('not_tested','success','failed')),
  last_tested_at timestamptz,
  last_error_code text,
  activated_by bigint REFERENCES public.platform_managers(manager_id),
  activated_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.school_integration_setup_access (
  registration_id bigint PRIMARY KEY REFERENCES public.school_registration_requests(registration_id) ON DELETE CASCADE,
  token_hash text NOT NULL UNIQUE,
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  last_used_at timestamptz
);

CREATE INDEX IF NOT EXISTS school_integrations_status_updated
  ON public.school_integrations(status, updated_at DESC);

ALTER TABLE public.school_integrations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.school_integration_setup_access ENABLE ROW LEVEL SECURITY;
REVOKE ALL PRIVILEGES ON TABLE public.school_integrations FROM anon, authenticated;
REVOKE ALL PRIVILEGES ON TABLE public.school_integration_setup_access FROM anon, authenticated;
