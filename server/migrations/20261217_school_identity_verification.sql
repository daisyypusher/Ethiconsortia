-- One-time school staff access codes are burned in the Ethiconsortia database.
-- School-owned identity records remain read-only.
CREATE TABLE IF NOT EXISTS public.school_staff_code_redemptions (
  school_id bigint NOT NULL REFERENCES public.schools(school_id) ON DELETE CASCADE,
  code_hash text NOT NULL,
  redeemed_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (school_id, code_hash)
);

ALTER TABLE public.school_staff_code_redemptions ENABLE ROW LEVEL SECURITY;
REVOKE ALL PRIVILEGES ON TABLE public.school_staff_code_redemptions FROM anon, authenticated;
