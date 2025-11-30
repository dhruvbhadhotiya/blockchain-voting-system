"""Session management utilities for authentication."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Iterable, Optional

from flask import Flask, Response, current_app, jsonify, session


class AuthSession:
    """Utility helpers for managing user sessions and roles."""

    USER_KEY = "auth_user"
    ROLES_KEY = "auth_roles"
    LAST_ACTIVE_KEY = "auth_last_active"

    @classmethod
    def init_app(cls, app: Flask) -> None:
        timeout_minutes = app.config.get("SESSION_TIMEOUT_MINUTES", 30)
        app.permanent_session_lifetime = timedelta(minutes=timeout_minutes)

        @app.before_request
        def _refresh_session() -> Optional[Response]:
            if cls.USER_KEY not in session:
                return None

            last_active = session.get(cls.LAST_ACTIVE_KEY)
            if last_active is None:
                cls._stamp_last_active()
                return None

            last_active_dt = datetime.fromisoformat(last_active)
            timeout = timedelta(minutes=timeout_minutes)
            if datetime.now(UTC) - last_active_dt > timeout:
                cls.logout()
                return jsonify({"error": "Session expired"}), 401

            cls._stamp_last_active()
            return None

    @classmethod
    def login(cls, identifier: str, roles: Iterable[str]) -> None:
        session.permanent = True
        session[cls.USER_KEY] = identifier
        session[cls.ROLES_KEY] = list(roles)
        cls._stamp_last_active()

    @classmethod
    def logout(cls) -> None:
        session.pop(cls.USER_KEY, None)
        session.pop(cls.ROLES_KEY, None)
        session.pop(cls.LAST_ACTIVE_KEY, None)

    @classmethod
    def current_user(cls) -> Optional[str]:
        return session.get(cls.USER_KEY)

    @classmethod
    def current_roles(cls) -> list[str]:
        roles = session.get(cls.ROLES_KEY, [])
        return roles if isinstance(roles, list) else []

    @classmethod
    def has_role(cls, *required_roles: str) -> bool:
        current = set(cls.current_roles())
        required = set(required_roles)
        return bool(current & required) if required else True

    @classmethod
    def _stamp_last_active(cls) -> None:
        session[cls.LAST_ACTIVE_KEY] = datetime.now(UTC).isoformat()
