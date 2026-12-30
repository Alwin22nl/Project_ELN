# import full library's
import os

# import partial library's
from dotenv import load_dotenv
from flask import Flask
from datetime import timedelta
from Context_processors import register_context_processors
from middleware import register_session_timeout

#importing routes
from routes.authentication import authentication_bp
from routes.admin import admin_bp
from routes.samples import sample_bp
from routes.dashboard import dashboard_bp
from routes.products import product_bp
from routes.overview import overview_bp
from routes.batch_search import batch_search_bp
from routes.change_request import change_request_bp
from routes.notifications import notification_bp
from routes.limits import limits_bp
from routes.limit_flags import limit_flags_bp
from routes.graphs import graphs_bp

# importing Test Routes
from routes.tests import test_bp
from routes.rheology import rheology_bp
from routes.skinformation import skinformation_bp
from routes.initial_tack import initial_tack_bp
from routes.density import density_bp
from routes.shore_a import shore_a_bp
from routes.adhesion import adhesion_bp
from routes.epdm_adhesion import epdm_adhesion_bp
from routes.curability import curability_bp
from routes.tensile import tensile_bp

# app specific logic
load_dotenv()
app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY")
app.permanent_session_lifetime = timedelta(hours=1)
app.config["SESSION_REFRESH_EACH_REQUEST"] = False
app.config.update(
    SESSION_COOKIE_SECURE=True,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax"
)


@app.template_filter("curability_thickness")
def format_curability_thickness(value):
    if value is None:
        return value
    return format(value, ".3f").replace(".", ",")


register_session_timeout(app)
register_context_processors(app)

# routes
app.register_blueprint(authentication_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(sample_bp)
app.register_blueprint(dashboard_bp)
app.register_blueprint(product_bp)
app.register_blueprint(overview_bp)
app.register_blueprint(batch_search_bp)
app.register_blueprint(change_request_bp)
app.register_blueprint(notification_bp)
app.register_blueprint(limits_bp)
app.register_blueprint(limit_flags_bp)
app.register_blueprint(graphs_bp)

# test routes
app.register_blueprint(test_bp)
app.register_blueprint(rheology_bp)
app.register_blueprint(skinformation_bp)
app.register_blueprint(initial_tack_bp)
app.register_blueprint(density_bp)
app.register_blueprint(shore_a_bp)
app.register_blueprint(adhesion_bp)
app.register_blueprint(epdm_adhesion_bp)
app.register_blueprint(curability_bp)
app.register_blueprint(tensile_bp)

if __name__ == "__main__":
    app.run(debug=False)