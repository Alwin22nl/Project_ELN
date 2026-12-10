from helper import get_post_login_endpoint, has_permission


def register_permissions_context(app):
    @app.context_processor
    def inject_permissions():
        return {
            "has_permission": has_permission,
            "get_post_login_endpoint": get_post_login_endpoint,
        }
