"""Application configuration for the blockchain voting system."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Settings:
    secret_key: str = os.getenv("FLASK_SECRET_KEY", "dev-secret-key")
    session_cookie_name: str = os.getenv("SESSION_COOKIE_NAME", "voting_session")
    database_path: Path = Path(os.getenv("DATABASE_PATH", "database/voting_system.db"))
    blockchain_path: Path = Path(os.getenv("BLOCKCHAIN_PATH", "data/blockchain.json"))
    session_timeout_minutes: int = int(os.getenv("SESSION_TIMEOUT_MINUTES", "30"))
    officer_username: str = os.getenv("OFFICER_USERNAME", "officer")
    officer_password: str = os.getenv("OFFICER_PASSWORD", "officerpass")
    admin_username: str = os.getenv("ADMIN_USERNAME", "admin")
    admin_password: str = os.getenv("ADMIN_PASSWORD", "adminpass")
    auto_mine_threshold: int = int(os.getenv("AUTO_MINE_THRESHOLD", "0"))
    backups_dir: Path = Path(os.getenv("BACKUP_DIR", "backups"))
    
    # Security settings
    enable_rate_limiting: bool = os.getenv("ENABLE_RATE_LIMITING", "true").lower() == "true"
    enable_csrf_protection: bool = os.getenv("ENABLE_CSRF_PROTECTION", "true").lower() == "true"
    max_login_attempts: int = int(os.getenv("MAX_LOGIN_ATTEMPTS", "5"))
    lockout_duration_minutes: int = int(os.getenv("LOCKOUT_DURATION_MINUTES", "15"))
    security_headers: bool = os.getenv("SECURITY_HEADERS", "true").lower() == "true"
    log_security_events: bool = os.getenv("LOG_SECURITY_EVENTS", "true").lower() == "true"


def load_settings() -> Settings:
    return Settings()
