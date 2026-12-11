BEGIN;

INSERT INTO role_permissions (role_name, permission_key)
SELECT role_name, 'karl_fischer.manage'
FROM role_permissions
WHERE permission_key = 'batches.manage'
ON CONFLICT DO NOTHING;

COMMIT;
