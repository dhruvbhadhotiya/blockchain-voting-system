"""Route blueprints for the Flask application."""

from .registration_routes import registration_blueprint
from .voting_routes import voting_blueprint
from .results_routes import results_blueprint
from .blockchain_viewer_routes import blockchain_viewer_blueprint
from .officer_routes import officer_blueprint
from .admin_routes import admin_blueprint
from .node_routes import node_blueprint
from .api_routes import api_blueprint

__all__ = [
    "registration_blueprint",
    "voting_blueprint",
    "results_blueprint",
    "blockchain_viewer_blueprint",
    "officer_blueprint",
    "admin_blueprint",
    "node_blueprint",
    "api_blueprint",
]
