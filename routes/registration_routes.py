"""Registration-related Flask routes."""
from __future__ import annotations

from datetime import date, datetime
from http import HTTPStatus

from flask import Blueprint, current_app, jsonify, render_template, request, url_for

from auth import AuthSession
from demo_accounts import login_demo_accounts
from user_manager import RegistrationError
from voting_engine import VotingEngineError

from .portal import get_node, get_voting_engine
from utils.security import (
    rate_limit, 
    require_csrf_token,
    validate_form_data,
    login_attempt_limiter,
    record_failed_login,
    clear_failed_login_attempts,
    log_security_event,
    check_suspicious_activity
)

registration_blueprint = Blueprint("registration", __name__, url_prefix="/registration")


@registration_blueprint.get("/form")
def render_registration_form():
    return render_template("registration.html")


@registration_blueprint.get("/login")
def render_login_form():
    demo_accounts = (
        login_demo_accounts()
        if current_app.config.get("DEMO_ACCOUNTS_ENABLED")
        else []
    )
    return render_template("login.html", demo_accounts=demo_accounts)


def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


@registration_blueprint.post("/register")
def register():
    """Register a new voter with security validation."""
    payload = request.get_json(silent=True) or {}
    
    print(f"Registration payload received: {payload}")
    
    # Basic validation
    required_fields = ['full_name', 'email', 'aadhaar_number', 'epic_number', 
                      'date_of_birth', 'mobile_number', 'address', 'password']
    
    for field in required_fields:
        if not payload.get(field):
            return jsonify({"error": f"{field.replace('_', ' ').title()} is required"}), HTTPStatus.BAD_REQUEST
    
    # Use UserManager instead of DatabaseManager directly
    user_manager = current_app.config["USER_MANAGER"]
    node = get_node()
    voting_engine = get_voting_engine()

    ledger = node.ledger_state()
    if ledger.election_status == "ended":
        return jsonify({"error": "Registration is closed: election has ended"}), HTTPStatus.CONFLICT

    try:
        # UserManager.register_user expects these exact parameters
        credentials = user_manager.register_user(
            full_name=payload['full_name'],
            email=payload['email'],
            aadhaar_number=payload['aadhaar_number'],
            epic_number=payload['epic_number'],
            date_of_birth=_parse_date(payload['date_of_birth']),
            mobile_number=payload['mobile_number'],
            address=payload['address'],
            password=payload['password']
        )

        # Record the voter commitment + wallet on-chain (officer/node signed).
        try:
            voting_engine.register_voter(
                voter_id=credentials["registration_id"],
                wallet_address=credentials["wallet_address"],
                signer_private_key=node.private_key,
                mine=True,
            )
        except VotingEngineError as exc:
            current_app.logger.error(f"On-chain voter registration failed: {exc}")
            return jsonify({"error": f"On-chain registration failed: {exc}"}), HTTPStatus.CONFLICT

        print(f"User created successfully: {credentials['registration_id']}")

        return jsonify({
            "message": "Registration successful",
            "registration_id": credentials['registration_id'],
            "wallet_address": credentials['wallet_address'],
            "private_key": credentials['private_key'],
        }), HTTPStatus.CREATED
        
    except RegistrationError as e:
        print(f"Registration validation error: {e}")
        return jsonify({"error": str(e)}), HTTPStatus.BAD_REQUEST
    except Exception as e:
        print(f"Registration error: {e}")
        current_app.logger.error(f"Registration error: {e}")
        return jsonify({"error": f"Registration failed: {str(e)}"}), HTTPStatus.INTERNAL_SERVER_ERROR


@registration_blueprint.post("/login")
# @rate_limit(max_requests=5, window_seconds=300)  # Temporarily disabled for testing
# @require_csrf_token  # Temporarily disabled for testing
def login():
    """Login with enhanced security checks."""
    # if check_suspicious_activity():
    #     return jsonify({"error": "Suspicious activity detected"}), 429
    
    payload = request.get_json(silent=True) or {}
    
    print(f"Login payload received: {payload}")  # Debug log
    print(f"Keys in payload: {list(payload.keys())}")  # Debug what fields were sent
    
    # Debug: Show character codes for registration_id
    reg_id = payload.get('registration_id', '')
    if reg_id:
        print(f"Registration ID bytes: {reg_id.encode('unicode_escape').decode('ascii')}")
        print(f"Registration ID repr: {repr(reg_id)}")
    
    database_manager = current_app.config["DATABASE_MANAGER"]
    
    # Check if all required fields are present
    required_fields = ['registration_id', 'password', 'private_key']
    missing_fields = [field for field in required_fields if not payload.get(field)]
    
    if missing_fields:
        print(f"Missing fields: {missing_fields}")
        return jsonify({
            "error": f"Missing required fields: {', '.join(missing_fields)}"
        }), HTTPStatus.BAD_REQUEST
    
    try:
        user = database_manager.authenticate_user(
            registration_id=payload.get('registration_id'),
            password=payload.get('password'),
            private_key=payload.get('private_key')
        )
        
        if user:
            AuthSession.login(payload.get('registration_id'), roles=["voter"])
            
            print(f"User logged in successfully: {payload.get('registration_id')}")  # Debug log
            
            return jsonify({
                "message": "Login successful",
                "redirect_url": url_for("voting.render_voting_portal"),
            }), HTTPStatus.OK
        else:
            print(f"Authentication failed for: {payload.get('registration_id')}")  # Debug log
            print(f"Reason: Invalid credentials (password or private key mismatch)")
            return jsonify({
                "error": "Invalid credentials. Please check your Registration ID, Password, and Private Key."
            }), HTTPStatus.UNAUTHORIZED
            
    except Exception as e:
        print(f"Login error: {e}")  # Debug log
        import traceback
        traceback.print_exc()
        current_app.logger.error(f"Login error: {e}")
        return jsonify({"error": str(e)}), HTTPStatus.INTERNAL_SERVER_ERROR


@registration_blueprint.post("/logout")
def voter_logout():
    AuthSession.logout()
    return jsonify({"message": "Logged out"}), HTTPStatus.OK
