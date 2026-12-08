-- Forwarding is opt-in for protected base roles; custom roles inherit that default.
UPDATE room_role_permissions p
SET can_forward_messages = false
FROM room_roles rr
WHERE rr.room_id = p.room_id
  AND rr.role_id = p.role_id
  AND rr.system_key IS NOT NULL
  AND p.can_forward_messages IS NULL;
