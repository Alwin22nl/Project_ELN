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
        "label": "Karl-Fischer",
        "permissions": (
            {
                "key": "karl_fischer.manage",
                "label": "Karl-Fischer registreren en beheren"
            },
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
            {"key": "test.shore_a", "label": "Hardheid"},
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
        "label": "Grafieken",
        "permissions": (
            {"key": "graphs.view", "label": "Grafieken bekijken"},
            {"key": "graphs.import", "label": "Temperatuur- en vochtigheidslogboek importeren"},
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

POST_LOGIN_DESTINATIONS = (
    ("dashboard.view", "dashboard.dashboard"),
    ("batch_search.page", "batch_search.batch_search"),
    ("batch_search.quick", "batch_search.batch_search"),
    ("test_catalog.view", "tests.tests"),
    ("graphs.view", "graphs.index"),
    ("graphs.import", "graphs.index"),
    ("batches.manage", "sample.sample"),
    ("karl_fischer.manage", "sample.mix_batches"),
    ("products.view", "product.products"),
    ("products.manage", "product.products"),
    ("results.view", "overview.overview_page"),
    ("limit_flags.view", "limit_flags.exceedances"),
    ("change_requests.create", "change_request.create_request"),
    ("change_requests.view_own", "change_request.my_requests"),
    ("change_requests.review", "change_request.approvals"),
    ("audit_logs.view", "admin.audit_logs_admin"),
    ("limits.manage", "limits.manage_limits"),
    ("test.rheology", "rheology.rheology"),
    ("test.skinformation", "skinformation.skinformation"),
    ("test.initial_tack", "initial_tack.initial_tack"),
    ("test.density", "density.density"),
    ("test.shore_a", "shore_a.shore_a"),
    ("test.adhesion", "adhesion.adhesion"),
    ("test.epdm_adhesion", "epdm_adhesion.epdm_adhesion"),
    ("test.curability", "curability.curability"),
    ("test.tensile", "tensile.tensile"),
)
