-- Preserve the institution type entered when a school selects "Other".
-- Existing applications retain their original school_type value and receive an empty detail.
ALTER TABLE public.school_registration_requests
  ADD COLUMN IF NOT EXISTS school_type_other text NOT NULL DEFAULT ''
  CHECK (char_length(school_type_other) <= 80);
