-- Dedicated platform Manager accounts, invitations, MFA, leadership succession, and audit history.
CREATE TABLE IF NOT EXISTS public.platform_managers (
  manager_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  full_name text NOT NULL CHECK (char_length(full_name) BETWEEN 2 AND 120),
  email text NOT NULL,
  username text NOT NULL CHECK (char_length(username) BETWEEN 3 AND 50),
  password_hash text NOT NULL,
  manager_role text NOT NULL DEFAULT 'manager' CHECK (manager_role IN ('manager','leader')),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','deactivated')),
  email_verified_at timestamptz,
  created_by bigint REFERENCES public.platform_managers(manager_id),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  last_seen_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS platform_managers_email_unique ON public.platform_managers (lower(email));
CREATE UNIQUE INDEX IF NOT EXISTS platform_managers_username_unique ON public.platform_managers (username);
CREATE UNIQUE INDEX IF NOT EXISTS platform_managers_one_leader ON public.platform_managers ((manager_role)) WHERE manager_role = 'leader';
CREATE INDEX IF NOT EXISTS platform_managers_status_created ON public.platform_managers (status, created_at DESC);

CREATE TABLE IF NOT EXISTS public.platform_manager_sessions (
  session_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  manager_id bigint NOT NULL REFERENCES public.platform_managers(manager_id) ON DELETE CASCADE,
  token_hash text NOT NULL UNIQUE,
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS platform_manager_sessions_manager ON public.platform_manager_sessions(manager_id, expires_at);

CREATE TABLE IF NOT EXISTS public.platform_manager_login_challenges (
  challenge_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  manager_id bigint NOT NULL REFERENCES public.platform_managers(manager_id) ON DELETE CASCADE,
  code_hash text NOT NULL,
  expires_at timestamptz NOT NULL,
  attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 8),
  created_at timestamptz NOT NULL DEFAULT now(),
  used_at timestamptz
);
CREATE INDEX IF NOT EXISTS platform_manager_login_challenges_recent
  ON public.platform_manager_login_challenges(manager_id, created_at DESC);

CREATE TABLE IF NOT EXISTS public.platform_manager_invitations (
  invitation_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  email text NOT NULL,
  full_name text NOT NULL,
  token_hash text NOT NULL UNIQUE,
  invited_by bigint NOT NULL REFERENCES public.platform_managers(manager_id),
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  accepted_at timestamptz,
  revoked_at timestamptz
);
CREATE INDEX IF NOT EXISTS platform_manager_invitations_email_created
  ON public.platform_manager_invitations(lower(email), created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS platform_manager_one_pending_invitation
  ON public.platform_manager_invitations(lower(email))
  WHERE accepted_at IS NULL AND revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS public.platform_manager_settings (
  singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
  leader_manager_id bigint REFERENCES public.platform_managers(manager_id),
  backup_manager_id bigint REFERENCES public.platform_managers(manager_id),
  updated_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO public.platform_manager_settings(singleton) VALUES (true)
ON CONFLICT (singleton) DO NOTHING;

CREATE TABLE IF NOT EXISTS public.platform_audit_log (
  audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  actor_manager_id bigint REFERENCES public.platform_managers(manager_id) ON DELETE SET NULL,
  action text NOT NULL,
  entity_type text NOT NULL,
  entity_id text,
  details jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS platform_audit_log_created ON public.platform_audit_log(created_at DESC);
CREATE INDEX IF NOT EXISTS platform_audit_log_actor_created ON public.platform_audit_log(actor_manager_id, created_at DESC);

CREATE TABLE IF NOT EXISTS public.platform_leader_succession_requests (
  succession_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  outgoing_leader_id bigint NOT NULL REFERENCES public.platform_managers(manager_id),
  backup_manager_id bigint NOT NULL REFERENCES public.platform_managers(manager_id),
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','cancelled','completed')),
  created_at timestamptz NOT NULL DEFAULT now(),
  effective_at timestamptz NOT NULL,
  completed_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS platform_one_pending_succession
  ON public.platform_leader_succession_requests ((status))
  WHERE status = 'pending';

ALTER TABLE public.school_registration_requests
  ADD COLUMN IF NOT EXISTS reviewed_by bigint REFERENCES public.platform_managers(manager_id),
  ADD COLUMN IF NOT EXISTS reviewed_at timestamptz,
  ADD COLUMN IF NOT EXISTS decline_reason text NOT NULL DEFAULT '';

ALTER TABLE public.platform_managers ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.platform_manager_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.platform_manager_login_challenges ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.platform_manager_invitations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.platform_manager_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.platform_audit_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.platform_leader_succession_requests ENABLE ROW LEVEL SECURITY;
REVOKE ALL PRIVILEGES ON TABLE public.platform_managers, public.platform_manager_sessions,
  public.platform_manager_login_challenges, public.platform_manager_invitations,
  public.platform_manager_settings, public.platform_audit_log,
  public.platform_leader_succession_requests
  FROM anon, authenticated;
