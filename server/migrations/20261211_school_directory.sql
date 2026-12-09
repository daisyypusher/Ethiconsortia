-- Ensure school directory metadata exists in fresh and existing deployments.
CREATE TABLE IF NOT EXISTS public.schools (
  school_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name text NOT NULL,
  adapter text NOT NULL DEFAULT 'demo_db',
  is_active boolean NOT NULL DEFAULT true
);
ALTER TABLE public.users
  ADD COLUMN IF NOT EXISTS school_id bigint REFERENCES public.schools(school_id);
