-- Store the type of the one verified school identity linked to each new account.
-- The identifier itself remains on users.school_staff_ref; no school directory is copied.
ALTER TABLE public.users
  ADD COLUMN IF NOT EXISTS school_identity_type text;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'users_school_identity_type_check'
      AND conrelid = 'public.users'::regclass
  ) THEN
    ALTER TABLE public.users
      ADD CONSTRAINT users_school_identity_type_check
      CHECK (school_identity_type IS NULL OR school_identity_type IN ('student','employee'));
  END IF;
END $$;

UPDATE public.users
SET school_identity_type = CASE WHEN role = 'student' THEN 'student' ELSE 'employee' END
WHERE school_id IS NOT NULL
  AND school_staff_ref IS NOT NULL
  AND school_identity_type IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS users_school_identity_unique
  ON public.users (school_id, school_identity_type, school_staff_ref)
  WHERE school_id IS NOT NULL
    AND school_identity_type IS NOT NULL
    AND school_staff_ref IS NOT NULL;
