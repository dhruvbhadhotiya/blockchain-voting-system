"""Application configuration for the blockchain voting system.

Configuration is read from environment variables at application startup so that
tests and deployments can override settings without re-importing the module.
A local ``.env`` file (if present) is loaded first without overriding variables
that are already set in the process environment.
"""
from __future__ import annotations

import logging
import os
import secrets
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

# Known placeholder / weak values that must never be used in production.
_PLACEHOLDER_SECRETS = frozenset(
    {
        "",
        "dev-secret-key",
        "test-secret",
        "change-me",
        "changeme",
        "secret",
        "secret-key",
        "your-secret-key",
        "adminpass",
        "officerpass",
        "password",
        "admin",
        "officer",
    }
)
_MIN_PRODUCTION_SECRET_LENGTH = 32
_MIN_PRODUCTION_PASSWORD_LENGTH = 8


class ConfigurationError(RuntimeError):
    """Raised when the application is configured unsafely."""


def _load_dotenv(path: Path) -> None:
    """Load ``KEY=VALUE`` pairs from a .env file into ``os.environ``.

    Existing environment variables take precedence so real deployments are
    never overridden by a committed or local dotenv file.
    """
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer, got {raw!r}") from exc


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a number, got {raw!r}") from exc


def _env_peer_list(name: str) -> tuple[str, ...]:
    raw = os.getenv(name, "")
    peers: list[str] = []
    for part in raw.split(","):
        candidate = part.strip().rstrip("/")
        if not candidate:
            continue
        if not (candidate.startswith("http://") or candidate.startswith("https://")):
            raise ConfigurationError(
                f"{name} entries must be http(s) URLs, got {candidate!r}"
            )
        if candidate not in peers:
            peers.append(candidate)
    return tuple(peers)


@dataclass(frozen=True)
class Settings:
    environment: str
    secret_key: str
    session_cookie_name: str
    session_cookie_secure: bool
    database_path: Path
    blockchain_path: Path
    session_timeout_minutes: int
    admin_username: str
    admin_password: str
    demo_accounts_enabled: bool
    auto_mine_threshold: int
    backups_dir: Path

    # Node / P2P settings
    network_id: str
    node_data_dir: Path
    peers: tuple[str, ...]
    network_token: str
    node_url: str
    miner_enabled: bool
    mining_difficulty: int
    sync_interval_seconds: float
    mining_interval_seconds: float
    mempool_max_size: int
    mempool_ttl_seconds: float
    max_tx_per_block: int

    # Security settings
    enable_rate_limiting: bool
    enable_csrf_protection: bool
    max_login_attempts: int
    lockout_duration_minutes: int
    security_headers: bool
    log_security_events: bool

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


def _generate_secret() -> str:
    return secrets.token_urlsafe(48)


def _generate_password() -> str:
    return secrets.token_urlsafe(16)


def _validate_production(settings: Settings, *, explicit: dict[str, bool]) -> None:
    """Fail fast when production is configured with unsafe credentials."""
    errors: list[str] = []

    secret = settings.secret_key
    if (
        not explicit.get("secret_key", False)
        or len(secret) < _MIN_PRODUCTION_SECRET_LENGTH
        or secret.strip().lower() in _PLACEHOLDER_SECRETS
    ):
        errors.append(
            "FLASK_SECRET_KEY must be explicitly set to a unique value of at least "
            f"{_MIN_PRODUCTION_SECRET_LENGTH} characters in production"
        )

    admin_password = settings.admin_password
    if (
        not explicit.get("admin_password", False)
        or len(admin_password) < _MIN_PRODUCTION_PASSWORD_LENGTH
        or admin_password.strip().lower() in _PLACEHOLDER_SECRETS
    ):
        errors.append(
            "ADMIN_PASSWORD must be explicitly set to a non-default value of at least "
            f"{_MIN_PRODUCTION_PASSWORD_LENGTH} characters in production"
        )

    if errors:
        raise ConfigurationError(
            "Unsafe production configuration:\n - " + "\n - ".join(errors)
        )


def load_settings(env_file: Path | str | None = ".env") -> Settings:
    """Read settings from the environment, validating production safety."""
    if env_file is not None:
        _load_dotenv(Path(env_file))

    environment = os.getenv("APP_ENV", "development").strip().lower()
    if environment not in {"development", "testing", "production"}:
        raise ConfigurationError(
            "APP_ENV must be one of: development, testing, production"
        )
    is_production = environment == "production"
    demo_accounts_enabled = (
        environment in {"development", "testing"}
        and _env_bool("DEMO_ACCOUNTS", default=True)
    )

    raw_secret = os.getenv("FLASK_SECRET_KEY")
    secret_explicit = raw_secret is not None and raw_secret.strip() != ""
    if secret_explicit:
        secret_key = raw_secret  # type: ignore[assignment]
    elif is_production:
        secret_key = ""
    else:
        secret_key = _generate_secret()
        logger.warning(
            "FLASK_SECRET_KEY not set; generated an ephemeral development secret. "
            "Sessions will not survive a restart."
        )

    raw_admin_password = os.getenv("ADMIN_PASSWORD")
    admin_explicit = raw_admin_password is not None and raw_admin_password.strip() != ""
    if admin_explicit:
        admin_password = raw_admin_password  # type: ignore[assignment]
    elif is_production:
        admin_password = ""
    else:
        admin_password = _generate_password()
        logger.warning(
            "ADMIN_PASSWORD not set; generated an ephemeral development password: %s",
            admin_password,
        )

    blockchain_path = Path(os.getenv("BLOCKCHAIN_PATH", "data/blockchain.json"))
    node_data_dir = Path(
        os.getenv("NODE_DATA_DIR") or str(blockchain_path.parent)
    )

    network_id = os.getenv("NETWORK_ID", "voting-network").strip()
    if not network_id:
        raise ConfigurationError("NETWORK_ID must not be empty")

    network_token = os.getenv("NETWORK_TOKEN", "").strip()
    if not network_token:
        network_token = secrets.token_urlsafe(32)
        logger.warning(
            "NETWORK_TOKEN not set; generated an ephemeral node network token. "
            "Set the same NETWORK_TOKEN on every node to connect a cluster."
        )

    mining_difficulty = _env_int("MINING_DIFFICULTY", 2)
    if mining_difficulty < 0:
        raise ConfigurationError("MINING_DIFFICULTY must be >= 0")
    sync_interval = _env_float("SYNC_INTERVAL_SECONDS", 10.0)
    if sync_interval <= 0:
        raise ConfigurationError("SYNC_INTERVAL_SECONDS must be > 0")
    mining_interval = _env_float("MINING_INTERVAL_SECONDS", 1.0)
    if mining_interval < 0:
        raise ConfigurationError("MINING_INTERVAL_SECONDS must be >= 0")
    mempool_max_size = _env_int("MEMPOOL_MAX_SIZE", 500)
    if mempool_max_size < 1:
        raise ConfigurationError("MEMPOOL_MAX_SIZE must be >= 1")
    mempool_ttl = _env_float("MEMPOOL_TTL_SECONDS", 600.0)
    if mempool_ttl <= 0:
        raise ConfigurationError("MEMPOOL_TTL_SECONDS must be > 0")
    max_tx_per_block = _env_int("MAX_TX_PER_BLOCK", 200)
    if max_tx_per_block < 1:
        raise ConfigurationError("MAX_TX_PER_BLOCK must be >= 1")

    settings = Settings(
        environment=environment,
        secret_key=secret_key,
        session_cookie_name=os.getenv("SESSION_COOKIE_NAME", "voting_session"),
        session_cookie_secure=_env_bool(
            "SESSION_COOKIE_SECURE", default=is_production
        ),
        database_path=Path(os.getenv("DATABASE_PATH", "database/voting_system.db")),
        blockchain_path=blockchain_path,
        session_timeout_minutes=_env_int("SESSION_TIMEOUT_MINUTES", 30),
        admin_username=os.getenv("ADMIN_USERNAME", "admin"),
        admin_password=admin_password,
        demo_accounts_enabled=demo_accounts_enabled,
        auto_mine_threshold=_env_int("AUTO_MINE_THRESHOLD", 0),
        backups_dir=Path(os.getenv("BACKUP_DIR", "backups")),
        network_id=network_id,
        node_data_dir=node_data_dir,
        peers=_env_peer_list("PEERS"),
        network_token=network_token,
        node_url=os.getenv("NODE_URL", "").strip().rstrip("/"),
        miner_enabled=_env_bool("MINER_ENABLED", default=False),
        mining_difficulty=mining_difficulty,
        sync_interval_seconds=sync_interval,
        mining_interval_seconds=mining_interval,
        mempool_max_size=mempool_max_size,
        mempool_ttl_seconds=mempool_ttl,
        max_tx_per_block=max_tx_per_block,
        enable_rate_limiting=_env_bool("ENABLE_RATE_LIMITING", default=True),
        enable_csrf_protection=_env_bool("ENABLE_CSRF_PROTECTION", default=True),
        max_login_attempts=_env_int("MAX_LOGIN_ATTEMPTS", 5),
        lockout_duration_minutes=_env_int("LOCKOUT_DURATION_MINUTES", 15),
        security_headers=_env_bool("SECURITY_HEADERS", default=True),
        log_security_events=_env_bool("LOG_SECURITY_EVENTS", default=True),
    )

    if is_production:
        _validate_production(
            settings,
            explicit={
                "secret_key": secret_explicit,
                "admin_password": admin_explicit,
            },
        )

    return settings
