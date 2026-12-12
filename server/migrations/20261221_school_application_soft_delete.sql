-- Retain school applications for audit while hiding deleted records from active Manager views.
ALTER TABLE public.school_registration_requests
  ADD COLUMN IF NOT EXISTS deleted_at timestamptz,
  ADD COLUMN IF NOT EXISTS deleted_by bigint REFERENCES public.platform_managers(manager_id);

CREATE INDEX IF NOT EXISTS school_registration_requests_active_status_created
  ON public.school_registration_requests (status, created_at DESC)
  WHERE deleted_at IS NULL;

COMMENT ON COLUMN public.school_registration_requests.deleted_at IS
  'Soft-deletion timestamp. The application and linked records remain retained for audit.';
COMMENT ON COLUMN public.school_registration_requests.deleted_by IS
  'Leader Manager who soft-deleted the application.';
