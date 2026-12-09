-- School onboarding inquiries are stored only in the Ethiconsortia application database.
-- This table contains no school-record credentials and does not connect to school databases.
CREATE TABLE IF NOT EXISTS public.school_registration_requests (
  registration_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  school_name text NOT NULL CHECK (char_length(school_name) BETWEEN 2 AND 180),
  school_type text NOT NULL CHECK (school_type IN (
    'K-12 school', 'College or university', 'Vocational or technical school', 'Other'
  )),
  country text NOT NULL CHECK (char_length(country) BETWEEN 2 AND 80),
  region text NOT NULL DEFAULT '',
  city text NOT NULL CHECK (char_length(city) BETWEEN 2 AND 100),
  website text NOT NULL DEFAULT '',
  contact_name text NOT NULL CHECK (char_length(contact_name) BETWEEN 2 AND 120),
  contact_role text NOT NULL CHECK (char_length(contact_role) BETWEEN 2 AND 120),
  contact_email text NOT NULL CHECK (char_length(contact_email) BETWEEN 5 AND 254),
  contact_phone text NOT NULL DEFAULT '',
  database_type text NOT NULL CHECK (database_type IN (
    'PostgreSQL', 'MySQL', 'Microsoft SQL Server', 'Oracle', 'Other', 'Not sure yet'
  )),
  database_version text NOT NULL DEFAULT '',
  integration_notes text NOT NULL DEFAULT '',
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'reviewing', 'approved', 'declined')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS school_registration_requests_email_created
  ON public.school_registration_requests (lower(contact_email), created_at DESC);
CREATE INDEX IF NOT EXISTS school_registration_requests_status_created
  ON public.school_registration_requests (status, created_at DESC);

ALTER TABLE public.school_registration_requests ENABLE ROW LEVEL SECURITY;
REVOKE ALL PRIVILEGES ON TABLE public.school_registration_requests FROM anon, authenticated;
