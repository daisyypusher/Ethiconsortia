-- Email verification for account creation.
ALTER TABLE public.users
  ADD COLUMN IF NOT EXISTS email_verified_at timestamptz;

CREATE TABLE IF NOT EXISTS public.email_verification_challenges (
  challenge_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  email text NOT NULL,
  code_hash text NOT NULL,
  verification_token_hash text,
  expires_at timestamptz NOT NULL,
  sent_at timestamptz NOT NULL DEFAULT now(),
  attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 8),
  verified_at timestamptz,
  consumed_at timestamptz
);
CREATE INDEX IF NOT EXISTS email_verification_email_sent
  ON public.email_verification_challenges(lower(email), sent_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS email_verification_token_unique
  ON public.email_verification_challenges(verification_token_hash)
  WHERE verification_token_hash IS NOT NULL;
ALTER TABLE public.email_verification_challenges ENABLE ROW LEVEL SECURITY;
REVOKE ALL PRIVILEGES ON TABLE public.email_verification_challenges FROM anon, authenticated;
