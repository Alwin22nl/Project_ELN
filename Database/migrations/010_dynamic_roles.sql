BEGIN;

CREATE TABLE app_roles (
    role_name VARCHAR(20) PRIMARY KEY
);

CREATE UNIQUE INDEX app_roles_role_name_lower_idx
ON app_roles (lower(role_name));

INSERT INTO app_roles (role_name)
VALUES
    ('QC'),
    ('R&D'),
    ('admin'),
    ('MANAGEMENT'),
    ('SALES');

UPDATE users
SET user_role = canonical.role_name
FROM (
    VALUES
        ('QC'),
        ('R&D'),
        ('admin'),
        ('MANAGEMENT'),
        ('SALES')
) AS canonical(role_name)
WHERE lower(users.user_role) = lower(canonical.role_name)
  AND users.user_role <> canonical.role_name;

INSERT INTO app_roles (role_name)
SELECT DISTINCT users.user_role
FROM users
WHERE NOT EXISTS (
    SELECT 1
    FROM app_roles
    WHERE lower(app_roles.role_name) = lower(users.user_role)
)
ON CONFLICT DO NOTHING;

ALTER TABLE users
ADD CONSTRAINT users_user_role_app_roles_fkey
FOREIGN KEY (user_role)
REFERENCES app_roles (role_name)
ON UPDATE CASCADE
ON DELETE RESTRICT;

ALTER TABLE role_permissions
ADD CONSTRAINT role_permissions_role_name_app_roles_fkey
FOREIGN KEY (role_name)
REFERENCES app_roles (role_name)
ON UPDATE CASCADE
ON DELETE CASCADE;

GRANT SELECT, INSERT, UPDATE, DELETE
ON app_roles
TO eln_app;

GRANT UPDATE (user_role, active)
ON users
TO eln_app;

COMMIT;
