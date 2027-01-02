"""Flask application entry point for the blockchain voting system."""
from __future__ import annotations

from datetime import timedelta
from flask import Flask, current_app, render_template, request, jsonify
import atexit
import threading
import time

from auth import AuthSession
from blockchain.node import NodeService
from config import load_settings
from demo_accounts import seed_demo_accounts
import database as db_module
DatabaseManager = db_module.DatabaseManager
from routes import (
    admin_blueprint,
    api_blueprint,
    blockchain_viewer_blueprint,
    node_blueprint,
    officer_blueprint,
    registration_blueprint,
    results_blueprint,
    voting_blueprint,
)  # type: ignore[attr-defined]
from routes.portal import sync_officers_to_chain
from officer_manager import OfficerManager
from user_manager import UserManager
from voting_engine import VotingEngine
from utils.security import security_headers, generate_csrf_token, cleanup_rate_limit_storage


def create_app() -> Flask:
    """Create and configure Flask application with security enhancements."""
    app = Flask(__name__)
    settings = load_settings()

    app.config.update(
        SECRET_KEY=settings.secret_key,
        SESSION_COOKIE_NAME=settings.session_cookie_name,
        SESSION_TIMEOUT_MINUTES=settings.session_timeout_minutes,
        ADMIN_USERNAME=settings.admin_username,
        ADMIN_PASSWORD=settings.admin_password,
        DEMO_ACCOUNTS_ENABLED=settings.demo_accounts_enabled,
        AUTO_MINE_THRESHOLD=settings.auto_mine_threshold,
        BACKUP_DIR=settings.backups_dir,
        SECURITY_HEADERS=settings.security_headers,
        APP_ENV=settings.environment,
    )

    # Security configuration
    app.config.update({
        'SESSION_COOKIE_SECURE': settings.session_cookie_secure,
        'SESSION_COOKIE_HTTPONLY': True,
        'SESSION_COOKIE_SAMESITE': 'Lax',
        'PERMANENT_SESSION_LIFETIME': timedelta(minutes=settings.session_timeout_minutes)
    })

    database_manager = DatabaseManager(settings.database_path)
    user_manager = UserManager(database_manager)
    officer_manager = OfficerManager(database_manager)

    # Ensure legacy accounts have secp256k1 keys before seeding genesis roles.
    for user in database_manager.list_users():
        user_manager.ensure_signing_key(user)
    existing_officers = officer_manager.ensure_all_signing_keys()
    genesis_officers = [
        officer.wallet_address for officer in existing_officers if officer.wallet_address
    ]

    node_service = NodeService.from_settings(
        settings, genesis_officers=genesis_officers
    )
    voting_engine = VotingEngine(
        node_service,
        database_manager,
        auto_mine_threshold=settings.auto_mine_threshold,
    )

    if settings.demo_accounts_enabled:
        seeded = seed_demo_accounts(
            database=database_manager,
            officer_manager=officer_manager,
            voting_engine=voting_engine,
            node=node_service,
        )
        app.logger.info(
            "Demo accounts enabled (created %s officer(s), %s voter(s) on-chain)",
            seeded["officers"],
            seeded["voters"],
        )

    # Keep the SQLite cache and on-chain officer roles aligned with the chain.
    try:
        sync_officers_to_chain(database_manager, officer_manager, voting_engine, node_service)
        database_manager.rebuild_chain_cache(node_service.ledger_state())
    except Exception:  # pragma: no cover - startup reconciliation is best effort
        app.logger.exception("Failed to reconcile startup state with chain")

    app.config["DATABASE_MANAGER"] = database_manager
    app.config["USER_MANAGER"] = user_manager
    app.config["OFFICER_MANAGER"] = officer_manager
    app.config["VOTING_ENGINE"] = voting_engine
    app.config["NODE"] = node_service

    AuthSession.init_app(app)

    app.register_blueprint(registration_blueprint)
    app.register_blueprint(voting_blueprint)
    app.register_blueprint(results_blueprint)
    app.register_blueprint(blockchain_viewer_blueprint)
    app.register_blueprint(officer_blueprint)
    app.register_blueprint(admin_blueprint)
    app.register_blueprint(node_blueprint)
    app.register_blueprint(api_blueprint)

    if settings.peers or settings.miner_enabled:
        node_service.start()
        atexit.register(node_service.stop)

    @app.context_processor
    def inject_auth_context() -> dict[str, object]:
        return {
            "current_user": AuthSession.current_user(),
            "current_roles": AuthSession.current_roles(),
        }

    @app.route("/")
    def index() -> str:
        return render_template("landing.html")

    # Security middleware
    @app.before_request
    def before_request():
        """Security checks before each request."""
        # Skip security checks for static files
        if request.endpoint and request.endpoint == 'static':
            return

        # Add CSRF token to session for authenticated users
        if AuthSession.current_user():
            generate_csrf_token()

    @app.after_request
    def after_request(response):
        """Add security headers to all responses."""
        if current_app.config.get('SECURITY_HEADERS', True):
            return security_headers(response)
        return response

    # CSRF token endpoint
    @app.route('/csrf-token')
    def csrf_token():
        """Get CSRF token for client-side forms."""
        return jsonify({'csrf_token': generate_csrf_token()})

    # Start background cleanup task for rate limiting
    def start_cleanup_task():
        """Background task to cleanup rate limiting storage."""
        while True:
            time.sleep(300)  # Run every 5 minutes
            try:
                cleanup_rate_limit_storage()
            except Exception as e:
                app.logger.error(f"Cleanup task error: {e}")

    if settings.enable_rate_limiting:
        cleanup_thread = threading.Thread(target=start_cleanup_task, daemon=True)
        cleanup_thread.start()

    return app


def get_voting_engine(app: Flask | None = None) -> VotingEngine:
    flask_app = app or current_app
    return flask_app.config["VOTING_ENGINE"]


if __name__ == "__main__":
    import os

    debug = os.getenv("FLASK_DEBUG", "0").strip().lower() in {"1", "true", "yes", "on"}
    create_app().run(debug=debug)
