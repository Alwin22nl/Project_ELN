from Context_processors.notifications import register_notifications_context
from Context_processors.permissions import register_permissions_context

def register_context_processors(app):
    register_notifications_context(app)
    register_permissions_context(app)