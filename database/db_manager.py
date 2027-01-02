"""SQLite database manager for the blockchain voting system."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Dict, Generator, Optional

from .models import AuditLog, Candidate, ElectionState, Officer, User, utcnow

_DEFAULT_DB_PATH = Path("database/voting_system.db")


class DatabaseManager:
    """Handles SQLite operations for user data persistence."""

    def __init__(self, db_path: Path | str = _DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _initialize(self) -> None:
        with self.connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    registration_id TEXT NOT NULL UNIQUE,
                    full_name TEXT NOT NULL,
                    aadhaar_number TEXT NOT NULL UNIQUE,
                    epic_number TEXT NOT NULL UNIQUE,
                    date_of_birth TEXT NOT NULL,
                    address TEXT NOT NULL,
                    mobile_number TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    wallet_address TEXT NOT NULL UNIQUE,
                    private_key_hash TEXT NOT NULL,
                    private_key TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS officers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    full_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    wallet_address TEXT NOT NULL DEFAULT '',
                    private_key TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS candidates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    candidate_id TEXT NOT NULL UNIQUE,
                    full_name TEXT NOT NULL,
                    manifesto TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS election_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    status TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    details TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

            # Forward-migrate databases created before Phase 3 added signing keys.
            self._ensure_column(conn, "users", "private_key", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "officers", "wallet_address", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "officers", "private_key", "TEXT NOT NULL DEFAULT ''")

            state_row = conn.execute("SELECT id FROM election_state WHERE id = 1").fetchone()
            if state_row is None:
                conn.execute(
                    "INSERT INTO election_state (id, status, updated_at) VALUES (1, ?, ?)",
                    ("not_started", utcnow().isoformat()),
                )

    @staticmethod
    def _ensure_column(
        conn: sqlite3.Connection, table: str, column: str, definition: str
    ) -> None:
        columns = {
            row["name"]
            for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if column not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    @contextmanager
    def connection(self) -> Generator[sqlite3.Connection, None, None]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def add_user(self, user: User) -> User:
        timestamp = utcnow()
        user.created_at = user.created_at or timestamp
        user.updated_at = user.updated_at or timestamp
        with self.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO users (
                    registration_id,
                    full_name,
                    aadhaar_number,
                    epic_number,
                    date_of_birth,
                    address,
                    mobile_number,
                    email,
                    password_hash,
                    wallet_address,
                    private_key_hash,
                    private_key,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user.registration_id,
                    user.full_name,
                    user.aadhaar_number,
                    user.epic_number,
                    user.date_of_birth.isoformat(),
                    user.address,
                    user.mobile_number,
                    user.email,
                    user.password_hash,
                    user.wallet_address,
                    user.private_key_hash,
                    user.private_key,
                    user.created_at.isoformat(),
                    user.updated_at.isoformat(),
                ),
            )
            user.id = cursor.lastrowid
        return user

    def _row_to_user(self, row: sqlite3.Row | None) -> Optional[User]:
        if row is None:
            return None
        dob_str = row["date_of_birth"]
        created_at = datetime.fromisoformat(row["created_at"])
        updated_at = datetime.fromisoformat(row["updated_at"])
        return User(
            id=row["id"],
            registration_id=row["registration_id"],
            full_name=row["full_name"],
            aadhaar_number=row["aadhaar_number"],
            epic_number=row["epic_number"],
            date_of_birth=date.fromisoformat(dob_str),
            address=row["address"],
            mobile_number=row["mobile_number"],
            email=row["email"],
            password_hash=row["password_hash"],
            wallet_address=row["wallet_address"],
            private_key_hash=row["private_key_hash"],
            created_at=created_at,
            updated_at=updated_at,
            private_key=row["private_key"] if "private_key" in row.keys() else "",
        )

    def get_user_by_registration_id(self, registration_id: str) -> Optional[User]:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE registration_id = ?", (registration_id,)
            ).fetchone()
        return self._row_to_user(row)

    def update_user_keys(
        self,
        registration_id: str,
        *,
        wallet_address: str,
        private_key: str,
        private_key_hash: str,
    ) -> Optional[User]:
        with self.connection() as conn:
            conn.execute(
                """
                UPDATE users
                SET wallet_address = ?, private_key = ?, private_key_hash = ?, updated_at = ?
                WHERE registration_id = ?
                """,
                (
                    wallet_address,
                    private_key,
                    private_key_hash,
                    utcnow().isoformat(),
                    registration_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM users WHERE registration_id = ?", (registration_id,)
            ).fetchone()
        return self._row_to_user(row)

    def update_user_password(
        self, registration_id: str, password_hash: str
    ) -> Optional[User]:
        with self.connection() as conn:
            conn.execute(
                """
                UPDATE users
                SET password_hash = ?, updated_at = ?
                WHERE registration_id = ?
                """,
                (password_hash, utcnow().isoformat(), registration_id),
            )
            row = conn.execute(
                "SELECT * FROM users WHERE registration_id = ?", (registration_id,)
            ).fetchone()
        return self._row_to_user(row)

    def get_user_by_field(self, field: str, value: str) -> Optional[User]:
        allowed = {
            "aadhaar_number",
            "epic_number",
            "email",
            "wallet_address",
            "registration_id",
        }
        if field not in allowed:
            raise ValueError(f"Unsupported lookup field: {field}")
        query = f"SELECT * FROM users WHERE {field} = ?"
        with self.connection() as conn:
            row = conn.execute(query, (value,)).fetchone()
        return self._row_to_user(row)

    def authenticate_user(self, registration_id: str, password: str, private_key: str) -> Optional[User]:
        """Authenticate a user with registration ID, password, and private key hash."""
        user = self.get_user_by_registration_id(registration_id)
        if not user:
            return None

        from utils.passwords import verify_password

        if not verify_password(user.password_hash, password):
            return None

        from user_manager import _hash_private_key

        if _hash_private_key(private_key) != user.private_key_hash:
            return None

        return user

    def get_user_by_aadhaar(self, aadhaar_number: str) -> Optional[User]:
        """Get user by Aadhaar number."""
        return self.get_user_by_field("aadhaar_number", aadhaar_number)
    
    def get_user_by_epic(self, epic_number: str) -> Optional[User]:
        """Get user by EPIC number."""
        return self.get_user_by_field("epic_number", epic_number)
    
    def get_user_by_email(self, email: str) -> Optional[User]:
        """Get user by email."""
        return self.get_user_by_field("email", email)

    def update_user_timestamp(self, user_id: int) -> None:
        with self.connection() as conn:
            conn.execute(
                "UPDATE users SET updated_at = ? WHERE id = ?",
                (utcnow().isoformat(), user_id),
            )

    # Officer management ---------------------------------------------------

    def _row_to_officer(self, row: sqlite3.Row | None) -> Optional[Officer]:
        if row is None:
            return None
        return Officer(
            id=row["id"],
            username=row["username"],
            full_name=row["full_name"],
            password_hash=row["password_hash"],
            is_active=bool(row["is_active"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            wallet_address=row["wallet_address"] if "wallet_address" in row.keys() else "",
            private_key=row["private_key"] if "private_key" in row.keys() else "",
        )

    def add_officer(self, officer: Officer) -> Officer:
        timestamp = utcnow()
        officer.created_at = officer.created_at or timestamp
        officer.updated_at = officer.updated_at or timestamp
        with self.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO officers (
                    username, full_name, password_hash, is_active,
                    wallet_address, private_key, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    officer.username,
                    officer.full_name,
                    officer.password_hash,
                    1 if officer.is_active else 0,
                    officer.wallet_address,
                    officer.private_key,
                    officer.created_at.isoformat(),
                    officer.updated_at.isoformat(),
                ),
            )
            officer.id = cursor.lastrowid
        return officer

    def get_officer_by_username(self, username: str) -> Optional[Officer]:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM officers WHERE username = ?", (username,)
            ).fetchone()
        return self._row_to_officer(row)

    def list_officers(self) -> list[Officer]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM officers ORDER BY created_at ASC"
            ).fetchall()
        return [o for row in rows if (o := self._row_to_officer(row)) is not None]

    def update_officer(
        self,
        username: str,
        *,
        full_name: Optional[str] = None,
        password_hash: Optional[str] = None,
        is_active: Optional[bool] = None,
        wallet_address: Optional[str] = None,
        private_key: Optional[str] = None,
    ) -> Optional[Officer]:
        fields: list[str] = []
        values: list[object] = []
        if full_name is not None:
            fields.append("full_name = ?")
            values.append(full_name)
        if password_hash is not None:
            fields.append("password_hash = ?")
            values.append(password_hash)
        if is_active is not None:
            fields.append("is_active = ?")
            values.append(1 if is_active else 0)
        if wallet_address is not None:
            fields.append("wallet_address = ?")
            values.append(wallet_address)
        if private_key is not None:
            fields.append("private_key = ?")
            values.append(private_key)
        if not fields:
            return self.get_officer_by_username(username)
        values.append(utcnow().isoformat())
        values.append(username)
        with self.connection() as conn:
            conn.execute(
                f"UPDATE officers SET {', '.join(fields)}, updated_at = ? WHERE username = ?",
                values,
            )
            row = conn.execute(
                "SELECT * FROM officers WHERE username = ?", (username,)
            ).fetchone()
        return self._row_to_officer(row)

    def delete_officer(self, username: str) -> bool:
        with self.connection() as conn:
            cursor = conn.execute(
                "DELETE FROM officers WHERE username = ?", (username,)
            )
            return cursor.rowcount > 0

    def count_officers(self) -> int:
        with self.connection() as conn:
            row = conn.execute("SELECT COUNT(*) FROM officers").fetchone()
        return int(row[0]) if row is not None else 0

    # Candidate management -------------------------------------------------

    def _row_to_candidate(self, row: sqlite3.Row | None) -> Optional[Candidate]:
        if row is None:
            return None
        return Candidate(
            id=row["id"],
            candidate_id=row["candidate_id"],
            full_name=row["full_name"],
            manifesto=row["manifesto"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    def add_candidate(self, *, candidate_id: str, full_name: str, manifesto: str) -> Candidate:
        now = utcnow()
        with self.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO candidates (candidate_id, full_name, manifesto, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (candidate_id, full_name, manifesto, now.isoformat(), now.isoformat()),
            )
            new_id = cursor.lastrowid
            row = conn.execute("SELECT * FROM candidates WHERE id = ?", (new_id,)).fetchone()
        candidate = self._row_to_candidate(row)
        if candidate is None:
            raise RuntimeError("Failed to insert candidate")
        return candidate

    def list_candidates(self) -> list[Candidate]:
        with self.connection() as conn:
            rows = conn.execute("SELECT * FROM candidates ORDER by created_at ASC").fetchall()
        return [candidate for row in rows if (candidate := self._row_to_candidate(row)) is not None]

    def get_candidate(self, candidate_id: str) -> Optional[Candidate]:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM candidates WHERE candidate_id = ?",
                (candidate_id,),
            ).fetchone()
        return self._row_to_candidate(row)

    def update_candidate(
        self,
        candidate_id: str,
        *,
        full_name: Optional[str] = None,
        manifesto: Optional[str] = None,
    ) -> Optional[Candidate]:
        fields: list[str] = []
        values: list[str] = []
        if full_name is not None:
            fields.append("full_name = ?")
            values.append(full_name)
        if manifesto is not None:
            fields.append("manifesto = ?")
            values.append(manifesto)
        if not fields:
            return self.get_candidate(candidate_id)
        values.append(utcnow().isoformat())
        values.append(candidate_id)

        with self.connection() as conn:
            conn.execute(
                f"UPDATE candidates SET {', '.join(fields)}, updated_at = ? WHERE candidate_id = ?",
                values,
            )
            row = conn.execute(
                "SELECT * FROM candidates WHERE candidate_id = ?",
                (candidate_id,),
            ).fetchone()
        return self._row_to_candidate(row)

    def delete_candidate(self, candidate_id: str) -> None:
        with self.connection() as conn:
            conn.execute("DELETE FROM candidates WHERE candidate_id = ?", (candidate_id,))

    # Election state -------------------------------------------------------

    def get_election_state(self) -> ElectionState:
        with self.connection() as conn:
            row = conn.execute("SELECT status, updated_at FROM election_state WHERE id = 1").fetchone()
        if row is None:
            # Should not happen, but provide a fallback to re-seed.
            return ElectionState(status="not_started", updated_at=utcnow())
        return ElectionState(status=row["status"], updated_at=datetime.fromisoformat(row["updated_at"]))

    def set_election_state(self, status: str) -> ElectionState:
        now = utcnow()
        with self.connection() as conn:
            conn.execute(
                "UPDATE election_state SET status = ?, updated_at = ? WHERE id = 1",
                (status, now.isoformat()),
            )
        return ElectionState(status=status, updated_at=now)

    # Chain-derived cache/index -------------------------------------------

    @staticmethod
    def _cache_timestamp(value: object, fallback: str) -> str:
        if isinstance(value, str) and value:
            return value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return datetime.fromtimestamp(float(value), UTC).isoformat()
        return fallback

    def rebuild_chain_cache(self, state) -> dict[str, object]:
        """Rebuild candidate/election cache tables from ledger state."""
        now = utcnow().isoformat()
        candidates = dict(getattr(state, "candidates", {}) or {})
        tallies = dict(getattr(state, "tallies", {}) or {})
        status = getattr(state, "election_status", "not_started")
        with self.connection() as conn:
            conn.execute("DELETE FROM candidates")
            for candidate_id, candidate in candidates.items():
                created = self._cache_timestamp(candidate.get("created_at"), now)
                updated = self._cache_timestamp(candidate.get("updated_at"), created)
                conn.execute(
                    """
                    INSERT INTO candidates (candidate_id, full_name, manifesto, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        candidate.get("candidate_id", candidate_id),
                        candidate.get("full_name", ""),
                        candidate.get("manifesto", ""),
                        created,
                        updated,
                    ),
                )
            updated_at = self._cache_timestamp(
                getattr(state, "election_updated_at", None), now
            )
            conn.execute(
                "UPDATE election_state SET status = ?, updated_at = ? WHERE id = 1",
                (status, updated_at),
            )
        return {
            "candidates": len(candidates),
            "election_status": status,
            "voters": len(getattr(state, "voters", {}) or {}),
            "tallies": tallies,
        }

    # Audit logs -----------------------------------------------------------

    def add_audit_log(self, *, actor: str, action: str, details: str = "") -> AuditLog:
        now = utcnow()
        with self.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO audit_logs (actor, action, details, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (actor, action, details, now.isoformat()),
            )
            log_id = cursor.lastrowid
            row = conn.execute("SELECT * FROM audit_logs WHERE id = ?", (log_id,)).fetchone()
        audit_log = self._row_to_audit_log(row)
        if audit_log is None:
            raise RuntimeError("Failed to insert audit log")
        return audit_log

    def list_audit_logs(self, limit: int = 50) -> list[AuditLog]:
        limit = max(limit, 1)
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [log for row in rows if (log := self._row_to_audit_log(row)) is not None]

    def _row_to_audit_log(self, row: sqlite3.Row | None) -> Optional[AuditLog]:
        if row is None:
            return None
        return AuditLog(
            id=row["id"],
            actor=row["actor"],
            action=row["action"],
            details=row["details"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def list_users(self) -> list[User]:
        with self.connection() as conn:
            rows = conn.execute("SELECT * FROM users").fetchall()
        return [user for row in rows if (user := self._row_to_user(row)) is not None]

    def count_users(self) -> int:
        with self.connection() as conn:
            row = conn.execute("SELECT COUNT(*) FROM users").fetchone()
        return int(row[0]) if row is not None else 0

    # Settings --------------------------------------------------------------

    def set_setting(self, key: str, value: str) -> None:
        value_str = str(value)
        timestamp = utcnow().isoformat()
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value_str, timestamp),
            )

    def get_setting(self, key: str) -> Optional[str]:
        with self.connection() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row is not None else None

    def list_settings(self) -> Dict[str, str]:
        with self.connection() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {row["key"]: row["value"] for row in rows}

    @property
    def database_path(self) -> Path:
        return self.db_path


__all__ = ["DatabaseManager"]
