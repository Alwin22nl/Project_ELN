from helper import has_permission


def register_permissions_context(app):
    @app.context_processor
    def inject_permissions():
        return {"has_permission": has_permission}
