-- Synthetic-only PostgreSQL fixture for Ethiconsortia integration testing.
-- Run only in the isolated school demo database, never in the application database.

CREATE TABLE IF NOT EXISTS public.ethiconsortia_demo_students (
  student_no text PRIMARY KEY,
  full_name text NOT NULL,
  enrollment_status text NOT NULL
);
CREATE TABLE IF NOT EXISTS public.ethiconsortia_demo_staff (
  staff_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  employee_no text NOT NULL UNIQUE,
  full_name text NOT NULL,
  role text NOT NULL,
  department_id text,
  department_name text,
  is_active boolean NOT NULL DEFAULT true
);
CREATE TABLE IF NOT EXISTS public.ethiconsortia_demo_staff_codes (
  code_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  staff_id bigint NOT NULL REFERENCES public.ethiconsortia_demo_staff(staff_id),
  code_hash text NOT NULL UNIQUE,
  expires_at timestamptz NOT NULL,
  used_at timestamptz
);

INSERT INTO public.ethiconsortia_demo_students (student_no, full_name, enrollment_status)
VALUES
  ('DEMO-STU-2026-001', 'Alex Demo Student', 'enrolled'),
  ('DEMO-STU-2026-002', 'Jordan Sample Learner', 'active'),
  ('DEMO-STU-2026-003', 'Taylor Inactive Learner', 'inactive')
ON CONFLICT (student_no) DO NOTHING;

INSERT INTO public.ethiconsortia_demo_staff
  (employee_no, full_name, role, department_id, department_name, is_active)
VALUES
  ('DEMO-EMP-001', 'Morgan Demo Professor', 'Professor', 'DEMO-SCI', 'Demo Science', true),
  ('DEMO-EMP-002', 'Casey Demo Administrator', 'Administrator', 'DEMO-OPS', 'Demo Operations', true),
  ('DEMO-EMP-003', 'Riley Inactive Staff', 'Professor', 'DEMO-SCI', 'Demo Science', false)
ON CONFLICT (employee_no) DO NOTHING;

INSERT INTO public.ethiconsortia_demo_staff_codes (staff_id, code_hash, expires_at, used_at)
SELECT s.staff_id, encode(sha256(convert_to(v.code, 'UTF8')), 'hex'),
       now() + interval '7 days', NULL
FROM (VALUES
  ('DEMO-EMP-001', 'DEMO-STAFF-PROF-2026'),
  ('DEMO-EMP-002', 'DEMO-STAFF-ADMIN-2026'),
  ('DEMO-EMP-003', 'DEMO-STAFF-INACTIVE-2026')
) AS v(employee_no, code)
JOIN public.ethiconsortia_demo_staff s USING (employee_no)
ON CONFLICT (code_hash) DO NOTHING;

INSERT INTO public.ethiconsortia_demo_staff_codes (staff_id, code_hash, expires_at, used_at)
SELECT s.staff_id, encode(sha256(convert_to('DEMO-STAFF-EXPIRED-2026', 'UTF8')), 'hex'),
       now() - interval '1 day', NULL
FROM public.ethiconsortia_demo_staff s
WHERE s.employee_no = 'DEMO-EMP-001'
ON CONFLICT (code_hash) DO NOTHING;

INSERT INTO public.ethiconsortia_demo_staff_codes (staff_id, code_hash, expires_at, used_at)
SELECT s.staff_id, encode(sha256(convert_to('DEMO-STAFF-USED-2026', 'UTF8')), 'hex'),
       now() + interval '7 days', now()
FROM public.ethiconsortia_demo_staff s
WHERE s.employee_no = 'DEMO-EMP-001'
ON CONFLICT (code_hash) DO NOTHING;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ethiconsortia_demo_reader') THEN
    CREATE ROLE ethiconsortia_demo_reader
      LOGIN PASSWORD NULL
      NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
  END IF;
END
$$;

ALTER ROLE ethiconsortia_demo_reader SET default_transaction_read_only = on;
ALTER ROLE ethiconsortia_demo_reader SET statement_timeout = '8s';
ALTER ROLE ethiconsortia_demo_reader SET idle_in_transaction_session_timeout = '10s';
ALTER ROLE ethiconsortia_demo_reader SET lock_timeout = '2s';
ALTER ROLE ethiconsortia_demo_reader SET search_path = public;
ALTER ROLE ethiconsortia_demo_reader CONNECTION LIMIT 3;

GRANT CONNECT ON DATABASE postgres TO ethiconsortia_demo_reader;
GRANT USAGE ON SCHEMA public TO ethiconsortia_demo_reader;
REVOKE CREATE ON SCHEMA public FROM ethiconsortia_demo_reader;

REVOKE ALL PRIVILEGES ON TABLE
  public.ethiconsortia_demo_students,
  public.ethiconsortia_demo_staff,
  public.ethiconsortia_demo_staff_codes
FROM PUBLIC, anon, authenticated, service_role, ethiconsortia_demo_reader;
GRANT SELECT ON TABLE
  public.ethiconsortia_demo_students,
  public.ethiconsortia_demo_staff,
  public.ethiconsortia_demo_staff_codes
TO ethiconsortia_demo_reader;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON TABLE
  public.ethiconsortia_demo_students,
  public.ethiconsortia_demo_staff,
  public.ethiconsortia_demo_staff_codes
FROM ethiconsortia_demo_reader;

ALTER TABLE public.ethiconsortia_demo_students ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ethiconsortia_demo_staff ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ethiconsortia_demo_staff_codes ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ethiconsortia_demo_students' AND policyname='ethiconsortia_demo_reader_select') THEN
    CREATE POLICY ethiconsortia_demo_reader_select ON public.ethiconsortia_demo_students FOR SELECT TO ethiconsortia_demo_reader USING (true);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ethiconsortia_demo_staff' AND policyname='ethiconsortia_demo_reader_select') THEN
    CREATE POLICY ethiconsortia_demo_reader_select ON public.ethiconsortia_demo_staff FOR SELECT TO ethiconsortia_demo_reader USING (true);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ethiconsortia_demo_staff_codes' AND policyname='ethiconsortia_demo_reader_select') THEN
    CREATE POLICY ethiconsortia_demo_reader_select ON public.ethiconsortia_demo_staff_codes FOR SELECT TO ethiconsortia_demo_reader USING (true);
  END IF;
END
$$;

COMMENT ON TABLE public.ethiconsortia_demo_students IS 'Synthetic records for Ethiconsortia PostgreSQL integration testing only.';
COMMENT ON TABLE public.ethiconsortia_demo_staff IS 'Synthetic records for Ethiconsortia PostgreSQL integration testing only.';
COMMENT ON TABLE public.ethiconsortia_demo_staff_codes IS 'Synthetic one-time access codes for Ethiconsortia PostgreSQL integration testing only.';
