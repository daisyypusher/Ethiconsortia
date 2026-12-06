-- Pin trigger function name resolution to the public schema.
ALTER FUNCTION public.seed_room_read_cursors_for_member() SET search_path = public;
ALTER FUNCTION public.seed_room_read_cursors_for_sub_room() SET search_path = public;
