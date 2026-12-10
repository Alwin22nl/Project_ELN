BEGIN;

CREATE TABLE role_permissions (
    role_name VARCHAR(20) NOT NULL,
    permission_key VARCHAR(100) NOT NULL,
    PRIMARY KEY (role_name, permission_key)
);

INSERT INTO role_permissions (role_name, permission_key)
SELECT role_name, permission_key
FROM (
    VALUES
        ('R&D', 'dashboard.view'),
        ('R&D', 'batches.manage'),
        ('R&D', 'test_catalog.view'),
        ('R&D', 'test.rheology'),
        ('R&D', 'test.skinformation'),
        ('R&D', 'test.initial_tack'),
        ('R&D', 'test.density'),
        ('R&D', 'test.shore_a'),
        ('R&D', 'test.adhesion'),
        ('R&D', 'test.epdm_adhesion'),
        ('R&D', 'test.curability'),
        ('R&D', 'test.tensile'),
        ('R&D', 'products.view'),
        ('R&D', 'change_requests.create'),
        ('R&D', 'change_requests.view_own'),
        ('R&D', 'change_requests.review'),
        ('R&D', 'batch_search.quick'),
        ('R&D', 'limit_flags.view'),
        ('R&D', 'results.view'),
        ('QC', 'dashboard.view'),
        ('QC', 'batches.manage'),
        ('QC', 'test_catalog.view'),
        ('QC', 'test.rheology'),
        ('QC', 'test.skinformation'),
        ('QC', 'test.initial_tack'),
        ('QC', 'test.density'),
        ('QC', 'test.shore_a'),
        ('QC', 'test.adhesion'),
        ('QC', 'test.epdm_adhesion'),
        ('QC', 'test.curability'),
        ('QC', 'test.tensile'),
        ('QC', 'products.view'),
        ('QC', 'change_requests.create'),
        ('QC', 'change_requests.view_own'),
        ('QC', 'change_requests.review'),
        ('QC', 'batch_search.quick'),
        ('QC', 'limit_flags.view'),
        ('QC', 'results.view'),
        ('admin', 'dashboard.view'),
        ('admin', 'batches.manage'),
        ('admin', 'test_catalog.view'),
        ('admin', 'test.rheology'),
        ('admin', 'test.skinformation'),
        ('admin', 'test.initial_tack'),
        ('admin', 'test.density'),
        ('admin', 'test.shore_a'),
        ('admin', 'test.adhesion'),
        ('admin', 'test.epdm_adhesion'),
        ('admin', 'test.curability'),
        ('admin', 'test.tensile'),
        ('admin', 'products.view'),
        ('admin', 'products.manage'),
        ('admin', 'change_requests.create'),
        ('admin', 'change_requests.view_own'),
        ('admin', 'change_requests.review'),
        ('admin', 'batch_search.quick'),
        ('admin', 'limit_flags.view'),
        ('admin', 'results.view'),
        ('admin', 'audit_logs.view'),
        ('admin', 'limits.manage'),
        ('MANAGEMENT', 'limit_flags.view'),
        ('MANAGEMENT', 'results.view'),
        ('MANAGEMENT', 'batch_search.page'),
        ('SALES', 'batch_search.page')
) AS defaults(role_name, permission_key);

GRANT SELECT, INSERT, DELETE
ON role_permissions
TO eln_app;

COMMIT;
