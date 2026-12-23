import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
import uuid
from pathlib import Path

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

BASE_DIR = Path(__file__).resolve().parents[3]
_bearer = HTTPBearer(auto_error=False)


def _data_dir() -> Path:
    path = Path(os.getenv("CODEGUARD_DATA_DIR", str(BASE_DIR / "data"))).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _connect() -> sqlite3.Connection:
    database = sqlite3.connect(_data_dir() / "auth.sqlite3")
    database.execute(
        "CREATE TABLE IF NOT EXISTS users ("
        "id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, "
        "password_hash TEXT NOT NULL, created_at TEXT NOT NULL)"
    )
    columns = {row[1] for row in database.execute("PRAGMA table_info(users)").fetchall()}
    migrations = {
        "failed_attempts": "INTEGER NOT NULL DEFAULT 0",
        "locked_until": "INTEGER NOT NULL DEFAULT 0",
        "password_updated_at": "TEXT",
        "disabled": "INTEGER NOT NULL DEFAULT 0",
        "token_version": "INTEGER NOT NULL DEFAULT 0",
    }
    for column, definition in migrations.items():
        if column not in columns:
            database.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")
    database.execute(
        "CREATE TABLE IF NOT EXISTS refresh_sessions ("
        "id TEXT PRIMARY KEY, user_id TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE, "
        "expires_at INTEGER NOT NULL, created_at TEXT NOT NULL, revoked_at TEXT)"
    )
    database.execute(
        "CREATE TABLE IF NOT EXISTS password_reset_tokens ("
        "token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at INTEGER NOT NULL, "
        "used_at TEXT)"
    )
    database.execute("CREATE INDEX IF NOT EXISTS idx_refresh_sessions_user ON refresh_sessions(user_id)")
    database.execute("CREATE INDEX IF NOT EXISTS idx_password_reset_user ON password_reset_tokens(user_id)")
    return database


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
    return f"pbkdf2_sha256$200000${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt, digest = stored.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), salt.encode(), int(iterations)
        ).hex()
        return hmac.compare_digest(candidate, digest)
    except (ValueError, TypeError):
        return False


def create_user(username: str, password: str) -> dict:
    normalized = username.strip()
    if len(normalized) < 3 or len(normalized) > 100:
        raise HTTPException(status_code=400, detail="Username must be between 3 and 100 characters.")
    validate_password(password)
    user_id = str(uuid.uuid4())
    created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        with _connect() as database:
            database.execute(
                "INSERT INTO users(id, username, password_hash, created_at) VALUES (?, ?, ?, ?)",
                (user_id, normalized, hash_password(password), created_at),
            )
    except sqlite3.IntegrityError as error:
        raise HTTPException(status_code=409, detail="That username is already registered.") from error
    return {"id": user_id, "username": normalized, "created_at": created_at, "token_version": 0}


def authenticate_user(username: str, password: str) -> dict:
    row = _connect().execute(
        "SELECT id, username, password_hash, created_at, failed_attempts, locked_until, disabled, token_version "
        "FROM users WHERE username = ? COLLATE NOCASE",
        (username.strip(),),
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )
    now = int(time.time())
    if row[6]:
        raise HTTPException(status_code=403, detail="This account is disabled.")
    if row[5] and row[5] > now:
        raise HTTPException(
            status_code=429,
            detail="Account temporarily locked due to repeated failed login attempts.",
        )
    if not verify_password(password, row[2]):
        attempts = int(row[4] or 0) + 1
        locked_until = now + 15 * 60 if attempts >= 5 else 0
        with _connect() as database:
            database.execute(
                "UPDATE users SET failed_attempts = ?, locked_until = ? WHERE id = ?",
                (attempts, locked_until, row[0]),
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )
    with _connect() as database:
        database.execute(
            "UPDATE users SET failed_attempts = 0, locked_until = 0 WHERE id = ?", (row[0],)
        )
    return {"id": row[0], "username": row[1], "created_at": row[3], "token_version": int(row[7]) if len(row) > 7 else 0}


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _jwt_secret() -> str:
    secret = os.getenv("CODEGUARD_JWT_SECRET", "").strip()
    return secret or "codeguard-development-secret-change-before-production"


def create_access_token(user: dict) -> str:
    header = _base64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    lifetime = int(os.getenv("CODEGUARD_ACCESS_TOKEN_MINUTES", "15"))
    payload = _base64url(json.dumps({
        "sub": user["id"],
        "username": user["username"],
        "token_version": int(user.get("token_version", 0)),
        "exp": int(time.time()) + lifetime * 60,
        "iat": int(time.time()),
    }, separators=(",", ":")).encode())
    signature = hmac.new(_jwt_secret().encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest()
    return f"{header}.{payload}.{_base64url(signature)}"


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    token = credentials.credentials
    try:
        header, payload, signature = token.split(".")
        supplied = hmac.new(_jwt_secret().encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest()
        actual = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
        if not hmac.compare_digest(supplied, actual):
            raise ValueError("Invalid signature")
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if int(claims["exp"]) < int(time.time()):
            raise ValueError("Token expired")
        user_id = claims["sub"]
        token_version = int(claims.get("token_version", 0))
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(status_code=401, detail="Invalid or expired access token.")
    row = _connect().execute(
        "SELECT id, username, created_at, token_version FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="User account no longer exists.")
    if int(row[3]) != token_version:
        raise HTTPException(status_code=401, detail="Access token has been revoked.")
    return {"id": row[0], "username": row[1], "created_at": row[2], "token_version": int(row[3])}


def create_refresh_token(user: dict) -> str:
    token = secrets.token_urlsafe(48)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    lifetime_days = int(os.getenv("CODEGUARD_REFRESH_TOKEN_DAYS", "30"))
    expires_at = int(time.time()) + lifetime_days * 24 * 60 * 60
    session_id = str(uuid.uuid4())
    created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with _connect() as database:
        database.execute(
            "INSERT INTO refresh_sessions(id, user_id, token_hash, expires_at, created_at, revoked_at) "
            "VALUES (?, ?, ?, ?, ?, NULL)",
            (session_id, user["id"], token_hash, expires_at, created_at),
        )
    return token


def refresh_session(refresh_token: str) -> dict:
    token_hash = hashlib.sha256(refresh_token.encode()).hexdigest()
    row = _connect().execute(
        "SELECT id, user_id, expires_at, revoked_at FROM refresh_sessions WHERE token_hash = ?",
        (token_hash,),
    ).fetchone()
    if row is None or row[3] is not None or row[2] < int(time.time()):
        raise HTTPException(status_code=401, detail="Invalid or expired refresh session.")
    user_row = _connect().execute(
        "SELECT id, username, created_at, disabled, token_version FROM users WHERE id = ?", (row[1],)
    ).fetchone()
    if user_row is None or user_row[3]:
        raise HTTPException(status_code=401, detail="User account is unavailable.")
    user = {
        "id": user_row[0],
        "username": user_row[1],
        "created_at": user_row[2],
        "token_version": int(user_row[4]),
    }
    revoked_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with _connect() as database:
        database.execute(
            "UPDATE refresh_sessions SET revoked_at = ? WHERE id = ?", (revoked_at, row[0])
        )
    return {
        "access_token": create_access_token(user),
        "refresh_token": create_refresh_token(user),
        "token_type": "bearer",
        "user": user,
    }


def revoke_refresh_token(refresh_token: str, user_id: str | None = None) -> None:
    token_hash = hashlib.sha256(refresh_token.encode()).hexdigest()
    revoked_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with _connect() as database:
        if user_id is None:
            database.execute(
                "UPDATE refresh_sessions SET revoked_at = ? WHERE token_hash = ?",
                (revoked_at, token_hash),
            )
        else:
            database.execute(
                "UPDATE refresh_sessions SET revoked_at = ? WHERE token_hash = ? AND user_id = ?",
                (revoked_at, token_hash, user_id),
            )


def revoke_all_sessions(user_id: str) -> None:
    revoked_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with _connect() as database:
        database.execute(
            "UPDATE refresh_sessions SET revoked_at = ? "
            "WHERE user_id = ? AND revoked_at IS NULL",
            (revoked_at, user_id),
        )


def change_password(user_id: str, current_password: str, new_password: str) -> None:
    row = _connect().execute(
        "SELECT password_hash FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if row is None or not verify_password(current_password, row[0]):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    validate_password(new_password)
    updated_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with _connect() as database:
        database.execute(
            "UPDATE users SET password_hash = ?, password_updated_at = ?, "
            "failed_attempts = 0, locked_until = 0, token_version = token_version + 1 WHERE id = ?",
            (hash_password(new_password), updated_at, user_id),
        )
    revoke_all_sessions(user_id)


def validate_password(password: str) -> None:
    if len(password) < 8 or len(password) > 128:
        raise HTTPException(status_code=400, detail="Password must be between 8 and 128 characters.")
    if not any(character.islower() for character in password) or not any(
        character.isupper() for character in password
    ) or not any(character.isdigit() for character in password):
        raise HTTPException(
            status_code=400,
            detail="Password must contain uppercase, lowercase, and numeric characters.",
        )


def create_password_reset_token(username: str) -> str | None:
    row = _connect().execute(
        "SELECT id FROM users WHERE username = ? COLLATE NOCASE", (username.strip(),)
    ).fetchone()
    if row is None:
        return None
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    expires_at = int(time.time()) + 30 * 60
    with _connect() as database:
        database.execute(
            "DELETE FROM password_reset_tokens WHERE user_id = ?", (row[0],)
        )
        database.execute(
            "INSERT INTO password_reset_tokens(token_hash, user_id, expires_at, used_at) "
            "VALUES (?, ?, ?, NULL)",
            (token_hash, row[0], expires_at),
        )
    return token


def confirm_password_reset(token: str, new_password: str) -> None:
    validate_password(new_password)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    row = _connect().execute(
        "SELECT user_id, expires_at, used_at FROM password_reset_tokens WHERE token_hash = ?",
        (token_hash,),
    ).fetchone()
    if row is None or row[2] is not None or row[1] < int(time.time()):
        raise HTTPException(status_code=400, detail="Password reset token is invalid or expired.")
    used_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with _connect() as database:
        database.execute(
            "UPDATE password_reset_tokens SET used_at = ? WHERE token_hash = ?",
            (used_at, token_hash),
        )
        database.execute(
            "UPDATE users SET password_hash = ?, password_updated_at = ?, "
            "failed_attempts = 0, locked_until = 0, token_version = token_version + 1 WHERE id = ?",
            (hash_password(new_password), used_at, row[0]),
        )
    revoke_all_sessions(row[0])
