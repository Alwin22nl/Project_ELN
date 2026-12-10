ADMIN_ROLE = "admin"

PERMISSION_GROUPS = (
    {
        "label": "Dashboard en batches",
        "permissions": (
            {"key": "dashboard.view", "label": "Dashboard bekijken"},
            {"key": "batches.manage", "label": "Batches registreren en beheren"},
        ),
    },
    {
        "label": "Testen",
        "permissions": (
            {"key": "test_catalog.view", "label": "Testoverzicht bekijken"},
            {"key": "test.rheology", "label": "Rheologie"},
            {"key": "test.skinformation", "label": "Huidvorming"},
            {"key": "test.initial_tack", "label": "Initial Tack"},
            {"key": "test.density", "label": "Dichtheid"},
            {"key": "test.shore_a", "label": "Shore A"},
            {"key": "test.adhesion", "label": "Hechting"},
            {"key": "test.epdm_adhesion", "label": "EPDM Hechting"},
            {"key": "test.curability", "label": "Uitharding in Diepte"},
            {"key": "test.tensile", "label": "Treksterkte"},
        ),
    },
    {
        "label": "Producten",
        "permissions": (
            {"key": "products.view", "label": "Producten bekijken"},
            {"key": "products.manage", "label": "Producten aanmaken en beheren"},
        ),
    },
    {
        "label": "Resultaten en zoeken",
        "permissions": (
            {"key": "results.view", "label": "Resultaten bekijken"},
            {"key": "limit_flags.view", "label": "Limietoverschrijdingen bekijken"},
            {"key": "batch_search.quick", "label": "Zoeksnelkoppeling gebruiken"},
            {"key": "batch_search.page", "label": "Batch Zoeken openen"},
        ),
    },
    {
        "label": "Wijzigingsaanvragen",
        "permissions": (
            {"key": "change_requests.create", "label": "Wijzigingen aanvragen"},
            {"key": "change_requests.view_own", "label": "Eigen aanvragen bekijken"},
            {"key": "change_requests.review", "label": "Aanvragen beoordelen"},
        ),
    },
    {
        "label": "Beheer",
        "permissions": (
            {"key": "audit_logs.view", "label": "Correctielogboeken bekijken"},
            {"key": "limits.manage", "label": "Productlimieten beheren"},
        ),
    },
)

PERMISSION_KEYS = frozenset(
    permission["key"]
    for group in PERMISSION_GROUPS
    for permission in group["permissions"]
)
