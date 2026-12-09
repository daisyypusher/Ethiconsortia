-- Attach rooms to their owning school. Legacy rooms remain unassigned until their
-- school affiliation is verified; newly verified staff-created rooms carry school_id.
ALTER TABLE public.rooms
  ADD COLUMN IF NOT EXISTS school_id bigint REFERENCES public.schools(school_id);
CREATE INDEX IF NOT EXISTS rooms_school_department
  ON public.rooms(school_id, department_id);
