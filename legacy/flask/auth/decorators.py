"""Authentication decorators for Flask routes."""
from __future__ import annotations

from functools import wraps
from typing import Any, Callable, TypeVar

from flask import jsonify

from .session import AuthSession

F = TypeVar("F", bound=Callable[..., Any])


def login_required(func: F) -> F:
    @wraps(func)
    def wrapper(*args: Any, **kwargs: Any):
        if not AuthSession.current_user():
            return jsonify({"error": "Authentication required"}), 401
        return func(*args, **kwargs)

    return wrapper  # type: ignore[return-value]


def roles_required(*roles: str) -> Callable[[F], F]:
    def decorator(func: F) -> F:
        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any):
            if not AuthSession.current_user():
                return jsonify({"error": "Authentication required"}), 401
            if not AuthSession.has_role(*roles):
                return jsonify({"error": "Forbidden"}), 403
            return func(*args, **kwargs)

        return wrapper  # type: ignore[return-value]

    return decorator
