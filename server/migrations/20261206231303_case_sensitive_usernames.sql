-- Usernames preserve exact capitalization; email addresses remain case-insensitive.
-- Replace case-folded username uniqueness with exact-value uniqueness.
DROP INDEX IF EXISTS public.users_username_lower;
DROP INDEX IF EXISTS public.users_username_lower_uq;

CREATE UNIQUE INDEX IF NOT EXISTS users_username_exact
  ON public.users (username);
