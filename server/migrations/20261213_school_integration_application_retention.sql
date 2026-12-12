-- Preserve an approved school's configured identity integration when its application record is permanently removed.
-- A null registration_id means the original onboarding application was permanently deleted.
ALTER TABLE public.school_integrations
  ALTER COLUMN registration_id DROP NOT NULL;

ALTER TABLE public.school_integrations
  DROP CONSTRAINT IF EXISTS school_integrations_registration_id_fkey;

ALTER TABLE public.school_integrations
  ADD CONSTRAINT school_integrations_registration_id_fkey
  FOREIGN KEY (registration_id)
  REFERENCES public.school_registration_requests(registration_id)
  ON DELETE SET NULL;

COMMENT ON COLUMN public.school_integrations.registration_id IS
  'Original onboarding application, nullable when that application is permanently deleted. School identity and integration remain keyed by school_id.';
