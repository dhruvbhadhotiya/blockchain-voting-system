"""Admin portal routes."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
import sqlite3
import time
from pathlib import Path

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, url_for

from auth import AuthSession
from auth.decorators import login_required, roles_required
from demo_accounts import is_demo_admin
from officer_manager import OfficerError
from voting_engine import GovernanceError
from utils.security import require_csrf_token
from utils.security_middleware import get_security_stats, security_events, blocked_ips

from .portal import get_node, get_voting_engine, set_officer_role_on_chain

admin_blueprint = Blueprint("admin", __name__, url_prefix="/admin")

_ALLOWED_SETTINGS: dict[str, dict[str, int]] = {
    "session_timeout_minutes": {"min": 5, "max": 720},
    "auto_mine_threshold": {"min": 0, "max": 10_000},
}


def _verify_credentials(username: str, password: str) -> bool:
    config = current_app.config
    if (
        username == config.get("ADMIN_USERNAME")
        and password == config.get("ADMIN_PASSWORD")
    ):
        return True
    return bool(config.get("DEMO_ACCOUNTS_ENABLED")) and is_demo_admin(
        username, password
    )


def _get_backup_dir() -> Path:
    backup_dir = Path(current_app.config["BACKUP_DIR"])
    backup_dir.mkdir(parents=True, exist_ok=True)
    return backup_dir


def _safe_filename(candidate: str) -> str:
    # Prevent directory traversal by normalising to name component only.
    return Path(candidate).name


def _apply_runtime_settings() -> dict[str, int]:
    app = current_app
    database_manager = app.config["DATABASE_MANAGER"]
    overrides = database_manager.list_settings()

    session_timeout = int(
        overrides.get("session_timeout_minutes", app.config.get("SESSION_TIMEOUT_MINUTES", 30))
    )
    session_timeout = max(_ALLOWED_SETTINGS["session_timeout_minutes"]["min"], min(session_timeout, _ALLOWED_SETTINGS["session_timeout_minutes"]["max"]))

    auto_mine = int(overrides.get("auto_mine_threshold", app.config.get("AUTO_MINE_THRESHOLD", 0)))
    auto_mine = max(_ALLOWED_SETTINGS["auto_mine_threshold"]["min"], min(auto_mine, _ALLOWED_SETTINGS["auto_mine_threshold"]["max"]))

    app.config["SESSION_TIMEOUT_MINUTES"] = session_timeout
    app.permanent_session_lifetime = timedelta(minutes=session_timeout)

    app.config["AUTO_MINE_THRESHOLD"] = auto_mine
    voting_engine = app.config["VOTING_ENGINE"]
    voting_engine.auto_mine_threshold = auto_mine

    return {
        "session_timeout_minutes": session_timeout,
        "auto_mine_threshold": auto_mine,
    }


def _normalize_setting_value(key: str, value) -> int:
    if key not in _ALLOWED_SETTINGS:
        raise KeyError(key)
    if value is None:
        raise ValueError("value is required")
    try:
        numeric = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("value must be an integer") from exc

    limits = _ALLOWED_SETTINGS[key]
    if numeric < limits["min"] or numeric > limits["max"]:
        raise ValueError(
            f"value must be between {limits['min']} and {limits['max']}"
        )
    return numeric


@admin_blueprint.post("/login")
# @require_csrf_token  # Temporarily disabled for testing
def admin_login():
    payload = request.get_json(silent=True) or {}
    
    print(f"Admin login payload: {payload}")  # Debug log
    
    username = payload.get("username")
    password = payload.get("password")
    if not username or not password:
        return jsonify({"error": "username and password required"}), HTTPStatus.BAD_REQUEST

    if not _verify_credentials(username, password):
        return jsonify({"error": "Invalid admin credentials"}), HTTPStatus.UNAUTHORIZED

    AuthSession.login(username, roles=["admin"])
    return (
        jsonify(
            {
                "message": "Admin login successful",
                "redirect_url": url_for("admin.render_admin_portal"),
            }
        ),
        HTTPStatus.OK,
    )


@admin_blueprint.get("/portal")
def render_admin_portal():
    if "admin" not in AuthSession.current_roles():
        return redirect(url_for("registration.render_login_form"))
    return render_template("admin_dashboard.html")


@admin_blueprint.post("/logout")
@login_required
@roles_required("admin")
def admin_logout():
    AuthSession.logout()
    return jsonify({"message": "Admin logged out"}), HTTPStatus.OK


@admin_blueprint.get("/settings")
@login_required
@roles_required("admin")
def get_settings():
    applied = _apply_runtime_settings()
    database_manager = current_app.config["DATABASE_MANAGER"]
    stored = database_manager.list_settings()
    return (
        jsonify(
            {
                "effective": applied,
                "stored": stored,
                "allowed": {
                    key: {"min": limits["min"], "max": limits["max"]}
                    for key, limits in _ALLOWED_SETTINGS.items()
                },
            }
        ),
        HTTPStatus.OK,
    )


@admin_blueprint.post("/settings")
@login_required
@roles_required("admin")
def update_setting():
    payload = request.get_json(silent=True) or {}
    key = payload.get("key")
    value = payload.get("value")
    if key not in _ALLOWED_SETTINGS:
        return jsonify({"error": "Unsupported setting"}), HTTPStatus.BAD_REQUEST

    try:
        normalized = _normalize_setting_value(key, value)
    except ValueError as error:
        return jsonify({"error": str(error)}), HTTPStatus.BAD_REQUEST

    database_manager = current_app.config["DATABASE_MANAGER"]
    database_manager.set_setting(key, normalized)
    applied = _apply_runtime_settings()

    actor = AuthSession.current_user() or "admin"
    database_manager.add_audit_log(actor=actor, action="admin_setting_update", details=f"{key}={normalized}")

    return (
        jsonify({"message": "Setting updated", "effective": applied}),
        HTTPStatus.OK,
    )


@admin_blueprint.get("/backups")
@login_required
@roles_required("admin")
def list_backups():
    backup_dir = _get_backup_dir()
    backups = []
    for entry in sorted(backup_dir.glob("*.db"), key=lambda path: path.stat().st_mtime, reverse=True):
        stats = entry.stat()
        backups.append(
            {
                "filename": entry.name,
                "size_bytes": stats.st_size,
                "modified_at": datetime.fromtimestamp(stats.st_mtime, UTC).isoformat(),
            }
        )
    return jsonify({"backups": backups}), HTTPStatus.OK


@admin_blueprint.post("/backup")
@login_required
@roles_required("admin")
def create_backup():
    database_manager = current_app.config["DATABASE_MANAGER"]
    source_path = Path(database_manager.database_path)
    backup_dir = _get_backup_dir()
    timestamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
    backup_path = backup_dir / f"backup_{timestamp}.db"

    with sqlite3.connect(source_path) as source, sqlite3.connect(backup_path) as destination:
        source.backup(destination)

    actor = AuthSession.current_user() or "admin"
    database_manager.add_audit_log(actor=actor, action="admin_backup_create", details=backup_path.name)

    return (
        jsonify({
            "message": "Backup completed",
            "filename": backup_path.name,
            "created_at": datetime.now(UTC).isoformat(),
        }),
        HTTPStatus.CREATED,
    )


@admin_blueprint.post("/restore")
@login_required
@roles_required("admin")
def restore_backup():
    payload = request.get_json(silent=True) or {}
    filename = payload.get("filename")
    if not filename:
        return jsonify({"error": "filename is required"}), HTTPStatus.BAD_REQUEST

    backup_dir = _get_backup_dir()
    backup_path = backup_dir / _safe_filename(filename)
    if not backup_path.exists():
        return jsonify({"error": "Backup not found"}), HTTPStatus.NOT_FOUND

    database_manager = current_app.config["DATABASE_MANAGER"]
    destination_path = Path(database_manager.database_path)

    with sqlite3.connect(backup_path) as source, sqlite3.connect(destination_path) as destination:
        source.backup(destination)

    applied = _apply_runtime_settings()
    actor = AuthSession.current_user() or "admin"
    database_manager.add_audit_log(actor=actor, action="admin_backup_restore", details=backup_path.name)

    return (
        jsonify({"message": "Restore completed", "effective": applied}),
        HTTPStatus.OK,
    )


@admin_blueprint.post("/blockchain/reset")
@login_required
@roles_required("admin")
def reset_blockchain():
    payload = request.get_json(silent=True) or {}
    if payload.get("confirm") is not True:
        return jsonify({"error": "Confirmation required"}), HTTPStatus.BAD_REQUEST

    node = get_node()
    database_manager = current_app.config["DATABASE_MANAGER"]
    officer_manager = _officer_manager()
    officers = officer_manager.ensure_all_signing_keys()
    genesis_officers = [
        officer.wallet_address
        for officer in officers
        if officer.is_active and officer.wallet_address
    ]
    try:
        node.reset_chain(genesis_officers=genesis_officers)
    except Exception as exc:  # pragma: no cover - persistence failure path
        current_app.logger.error("Blockchain reset failed: %s", exc)
        return jsonify({"error": f"Blockchain reset failed: {exc}"}), HTTPStatus.INTERNAL_SERVER_ERROR
    database_manager.rebuild_chain_cache(node.ledger_state())

    actor = AuthSession.current_user() or "admin"
    database_manager.add_audit_log(actor=actor, action="admin_blockchain_reset", details="Blockchain reset to genesis")

    return jsonify({"message": "Blockchain reset to genesis block"}), HTTPStatus.OK


def _officer_to_dict(officer) -> dict:
    return {
        "id": officer.id,
        "username": officer.username,
        "full_name": officer.full_name,
        "is_active": officer.is_active,
        "created_at": officer.created_at.isoformat(),
        "updated_at": officer.updated_at.isoformat(),
    }


def _officer_manager():
    return current_app.config["OFFICER_MANAGER"]


@admin_blueprint.get("/officers")
@login_required
@roles_required("admin")
def list_officers():
    officers = [_officer_to_dict(o) for o in _officer_manager().list_officers()]
    return jsonify({"officers": officers, "count": len(officers)}), HTTPStatus.OK


@admin_blueprint.post("/officers")
@login_required
@roles_required("admin")
def create_officer():
    payload = request.get_json(silent=True) or {}
    username = payload.get("username", "")
    full_name = payload.get("full_name", "")
    password = payload.get("password", "")
    manager = _officer_manager()
    try:
        officer = manager.create_officer(
            username=username, full_name=full_name, password=password
        )
    except OfficerError as error:
        message = str(error)
        status = (
            HTTPStatus.CONFLICT
            if "already exists" in message
            else HTTPStatus.BAD_REQUEST
        )
        return jsonify({"error": message}), status

    try:
        set_officer_role_on_chain(
            get_voting_engine(),
            get_node(),
            officer.wallet_address,
            True,
            mine=True,
        )
    except Exception as error:  # keep DB and chain consistent
        manager.delete_officer(officer.username)
        return (
            jsonify({"error": f"Unable to authorize officer on-chain: {error}"}),
            HTTPStatus.CONFLICT,
        )

    actor = AuthSession.current_user() or "admin"
    current_app.config["DATABASE_MANAGER"].add_audit_log(
        actor=actor,
        action="admin_officer_create",
        details=f"Created officer {officer.username}",
    )
    return jsonify({"officer": _officer_to_dict(officer)}), HTTPStatus.CREATED


@admin_blueprint.patch("/officers/<username>")
@login_required
@roles_required("admin")
def update_officer(username: str):
    payload = request.get_json(silent=True) or {}
    manager = _officer_manager()
    officer = manager.database.get_officer_by_username(
        manager.normalize_username(username)
    )
    if officer is None:
        return jsonify({"error": "Officer not found"}), HTTPStatus.NOT_FOUND
    officer = manager.ensure_signing_key(officer)
    previous_active = officer.is_active

    changed: list[str] = []
    try:
        if "full_name" in payload:
            updated = manager.update_full_name(officer.username, payload["full_name"])
            officer = updated or officer
            changed.append("full_name")
        if "password" in payload:
            updated = manager.set_password(officer.username, payload["password"])
            officer = updated or officer
            changed.append("password")
        if "is_active" in payload:
            if not isinstance(payload["is_active"], bool):
                return jsonify({"error": "is_active must be a boolean"}), HTTPStatus.BAD_REQUEST
            updated = manager.set_active(officer.username, payload["is_active"])
            officer = updated or officer
            changed.append("is_active")
    except OfficerError as error:
        return jsonify({"error": str(error)}), HTTPStatus.BAD_REQUEST

    if not changed:
        return jsonify({"error": "Provide full_name, password, or is_active"}), HTTPStatus.BAD_REQUEST

    if "is_active" in changed:
        try:
            set_officer_role_on_chain(
                get_voting_engine(),
                get_node(),
                officer.wallet_address,
                officer.is_active,
                mine=True,
            )
        except GovernanceError as error:
            manager.set_active(officer.username, previous_active)
            return (
                jsonify({"error": f"Unable to update officer role on-chain: {error}"}),
                HTTPStatus.CONFLICT,
            )

    actor = AuthSession.current_user() or "admin"
    current_app.config["DATABASE_MANAGER"].add_audit_log(
        actor=actor,
        action="admin_officer_update",
        details=f"Updated officer {officer.username}: {', '.join(changed)}",
    )
    return jsonify({"officer": _officer_to_dict(officer)}), HTTPStatus.OK


@admin_blueprint.delete("/officers/<username>")
@login_required
@roles_required("admin")
def delete_officer(username: str):
    manager = _officer_manager()
    normalized = manager.normalize_username(username)
    officer = manager.database.get_officer_by_username(normalized)
    if officer is None:
        return jsonify({"error": "Officer not found"}), HTTPStatus.NOT_FOUND
    officer = manager.ensure_signing_key(officer)
    try:
        set_officer_role_on_chain(
            get_voting_engine(),
            get_node(),
            officer.wallet_address,
            False,
            mine=True,
        )
    except GovernanceError as error:
        return (
            jsonify({"error": f"Unable to revoke officer on-chain: {error}"}),
            HTTPStatus.CONFLICT,
        )
    if not manager.delete_officer(username):
        return jsonify({"error": "Officer not found"}), HTTPStatus.NOT_FOUND
    actor = AuthSession.current_user() or "admin"
    current_app.config["DATABASE_MANAGER"].add_audit_log(
        actor=actor,
        action="admin_officer_delete",
        details=f"Deleted officer {manager.normalize_username(username)}",
    )
    return "", HTTPStatus.NO_CONTENT


@admin_blueprint.get("/users")
@login_required
@roles_required("admin")
def list_users():
    database_manager = current_app.config["DATABASE_MANAGER"]
    users = [
        {
            "registration_id": user.registration_id,
            "full_name": user.full_name,
            "email": user.email,
            "wallet_address": user.wallet_address,
            "created_at": user.created_at.isoformat(),
        }
        for user in database_manager.list_users()
    ]
    return jsonify({"users": users, "count": len(users)}), HTTPStatus.OK


@admin_blueprint.get("/system-status")
@login_required
@roles_required("admin")
def system_status():
    node = get_node()
    state = node.ledger_state()
    return (
        jsonify(
            {
                "blockchain_valid": node.is_chain_valid(),
                "total_blocks": len(node.chain.blocks),
                "pending_transactions": len(node.pending_transactions()),
                "registered_voters": len(state.voters),
                "height": node.chain.height,
                "mempool_size": len(node.pending_transactions()),
            }
        ),
        HTTPStatus.OK,
    )


@admin_blueprint.get("/security/dashboard")
@login_required
@roles_required("admin")
def security_dashboard():
    """Get security monitoring dashboard data."""
    stats = get_security_stats()
    
    # Get recent security events
    now = time.time()
    last_hour = now - 3600
    
    recent_events = []
    for ip, events in security_events.items():
        for event in events:
            if event['timestamp'] > last_hour:
                recent_events.append({
                    'ip': ip,
                    'timestamp': event['timestamp'],
                    'type': event['type'],
                    'severity': event['severity'],
                    'endpoint': event['endpoint']
                })
    
    # Sort by timestamp, most recent first
    recent_events.sort(key=lambda x: x['timestamp'], reverse=True)
    
    return jsonify({
        'stats': stats,
        'recent_events': recent_events[:50],  # Last 50 events
        'blocked_ips': [
            {'ip': ip, 'expires': exp_time, 'remaining': max(0, exp_time - now)}
            for ip, exp_time in blocked_ips.items()
            if exp_time > now
        ]
    }), HTTPStatus.OK


@admin_blueprint.post("/security/unblock-ip")
@login_required
@roles_required("admin")
@require_csrf_token
def unblock_ip():
    """Manually unblock an IP address."""
    payload = request.get_json(silent=True) or {}
    ip = payload.get('ip')
    
    if not ip:
        return jsonify({'error': 'IP address is required'}), HTTPStatus.BAD_REQUEST
    
    if ip in blocked_ips:
        del blocked_ips[ip]
        
        # Log admin action
        database_manager = current_app.config["DATABASE_MANAGER"]
        actor = AuthSession.current_user() or "admin"
        database_manager.add_audit_log(
            actor=actor, 
            action="admin_unblock_ip", 
            details=f"Manually unblocked IP {ip}"
        )
        
        return jsonify({'message': f'IP {ip} unblocked successfully'}), HTTPStatus.OK
    else:
        return jsonify({'error': 'IP not found in blocked list'}), HTTPStatus.NOT_FOUND
