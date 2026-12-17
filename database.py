import sqlite3
import csv
import json
import os
import io
import logging
import secrets
import hashlib
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Any, Tuple
from core.db_engine import get_db_connection, get_sqlite_db_path, verify_schema_drift

logger = logging.getLogger("database")

#: The SQLite file this process writes to, resolved once at import time.
#:
#: Resolution: ``DB_PATH`` environment variable, else the repository default. Doing
#: this at import (instead of inside `get_connection`) is what keeps the module
#: attribute and the connection factory in agreement — callers that read
#: ``database.DB_PATH`` (backup/restore, the SQLite→PostgreSQL migrator, tests) then
#: observe the same file the application actually uses.
_DEFAULT_DB_PATH = get_sqlite_db_path(None)
DB_PATH = _DEFAULT_DB_PATH
#: The CSV mirror that `sync_to_csv()` rewrites after every lead insert/update.
#:
#: Phase 48A (F-48A-1): this path used to be pinned next to this module while the
#: *database* was redirectable through `DB_PATH`. A run that pointed `DB_PATH` at a
#: disposable database therefore still overwrote `leads.csv` in the repository root with
#: that throwaway database's rows: a developer's exported mirror was destroyed by a smoke
#: test, and the two files silently described different data. Measured during the Phase 48A
#: local startup run — `leads.db` and `gerege_crm_next.db` kept their hashes while
#: `leads.csv` was rewritten by the disposable database.
#:
#: `CSV_PATH` from the environment now redirects the mirror. The default is byte-for-byte
#: the old value, so an existing install (and `docker-compose.yml`, which bind-mounts
#: `./leads.csv`) behaves exactly as before unless it opts in. Read at import time, which
#: is after `core.db_engine` has loaded `.env`, so a `.env` value takes effect.
CSV_PATH = os.getenv("CSV_PATH", "").strip() or os.path.join(os.path.dirname(__file__), "leads.csv")
DEFAULT_PAGE_ID = "100799479495809"
DEFAULT_ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "ADMIN2026")


def resolved_sqlite_path() -> str:
    """The SQLite path the application is using right now.

    Single authority: `database.DB_PATH` is initialised from the environment at
    import, and may be rebound at runtime (tests, tooling). `core.schema_manager`
    consults this function so migrations always target the same file the repositories
    read and write — the split-brain that silently sent `init_db()`'s seed to
    `leads.db` while the app read a configured path.
    """
    return DB_PATH


def get_connection():
    """Нэгдсэн Authoritative Database Connection (PostgreSQL эсвэл SQLite WAL)"""
    return get_db_connection(sqlite_path=resolved_sqlite_path())


def mask_secret(secret: Optional[str], show_start: int = 6, show_end: int = 4) -> str:
    """Нууц токен болон түлхүүрүүдийг UI дээр ил задгай харагдахаас сэргийлж далдлах"""
    if not secret:
        return ""
    s = secret.strip()
    if len(s) <= (show_start + show_end):
        return "********"
    return f"{s[:show_start]}••••••••{s[-show_end:]}"

def hash_password(password: str, salt: Optional[str] = None) -> Tuple[str, str]:
    """PBKDF2 HMAC-SHA256 криптограф хэш үүсгэх"""
    if not salt:
        salt = secrets.token_hex(16)
    pw_hash = hashlib.pbkdf2_hmac(
        'sha256',
        password.encode('utf-8'),
        salt.encode('utf-8'),
        100000
    ).hex()
    return pw_hash, salt

def verify_password(password: str, stored_hash: str, salt: str) -> bool:
    """Нууц үгийг шалгах"""
    if not password or not stored_hash or not salt:
        return False
    calculated = hashlib.pbkdf2_hmac(
        'sha256',
        password.encode('utf-8'),
        salt.encode('utf-8'),
        100000
    ).hex()
    return hmac_equal(calculated, stored_hash)

def hmac_equal(a: str, b: str) -> bool:
    """Timing attack хамгаалалттай харьцуулалт"""
    return secrets.compare_digest(a, b)


#: Dummy credential for the unknown-account path (E-02 Phase 4).
#:
#: Generated once per process, so no fixed value can be recognised, and it is never stored
#: anywhere — nothing can authenticate against it.
_DUMMY_HASH, _DUMMY_SALT = hash_password(secrets.token_hex(32))


def dummy_password_verify(password: Optional[str]) -> bool:
    """
    Spend the same work as `verify_password` when there is no account to verify against.

    Why this exists: `authenticate_client_detailed` returns as soon as the account lookup
    misses, so an unknown username answered in ~6 ms while a known one took ~38 ms
    (measured, `docs/audit/evidence/e02_phase4_before.txt`). That 6x gap is a practical
    enumeration oracle — it tells an attacker which tenant names are real without ever
    needing a valid password.

    This runs the *same* PBKDF2-HMAC-SHA256 at the same iteration count as a real
    verification, against a throwaway credential, so both paths cost the same. It is a real
    verification rather than a `sleep` on purpose: a sleep has to be tuned to a cost that
    changes with hardware and configuration, while this tracks the real cost automatically.
    """
    verify_password(password or "", _DUMMY_HASH, _DUMMY_SALT)
    return False

def init_db():
    """Bring the database to the current schema, then seed first-run data.

    **The schema is no longer defined here.** `init_db()` used to execute ~350 lines
    of hand-written `CREATE TABLE` DDL plus an `ALTER TABLE ... ADD COLUMN` loop
    wrapped in bare `except: pass`. That was a second, independent schema definition
    next to `migrations/versions/0001_*.py`, and the two disagreed on every timestamp
    (`VARCHAR(64)` vs `TIMESTAMP`) and on ~91 string widths — so the database shape
    depended on how it happened to be created (findings P1-02 / P2-01).

    Now `core/models.py` + Alembic are the only authority:

      * an empty database is created by running the migrations (this function does it),
      * an existing database is upgraded in place, with data preserved,
      * the schema is guaranteed to be at `head` on return, or the call raises.

    Everything below is *data*, not structure: the default tenant row, its magic
    token, and a one-off cleanup of legacy URL-shaped `page_id` values.
    """
    from core.schema_manager import ensure_schema

    report = ensure_schema()
    logger.info(
        "Schema ready: %s (%s -> %s)",
        "upgraded" if report["upgraded"] else "already at head",
        report["from"] or "<empty>",
        report["to"],
    )

    conn = get_connection()
    try:
        cursor = conn.cursor()

        # Анхны Tuvshok хуудсыг автоматаар бүртгэж үүсгэх
        cursor.execute("SELECT page_id FROM pages WHERE page_id = ?", (DEFAULT_PAGE_ID,))
        row = cursor.fetchone()
        if not row:
            knowledge_file = os.path.join(os.path.dirname(__file__), "knowledge.json")
            k_json = "{}"
            if os.path.exists(knowledge_file):
                try:
                    with open(knowledge_file, "r", encoding="utf-8") as f:
                        k_json = f.read()
                except Exception:
                    pass
            
            from core.channel_settings import channel_env
            page_token = channel_env(DEFAULT_PAGE_ID, "META_PAGE_ACCESS_TOKEN")
            magic = secrets.token_urlsafe(24)
            cursor.execute("""
                INSERT INTO pages (
                    page_id, name, category, page_access_token, verify_token, is_active, 
                    knowledge_json, client_username, client_magic_token, monthly_token_limit, tokens_used
                )
                VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, 200000, 0)
            """, (
                DEFAULT_PAGE_ID,
                "Gerege AI Үндсэн Салбар",
                "entertainment",
                page_token,
                # B1 (Phase 52): was the published literal, so the default page of every fresh
                # install carried a verify token that this repository prints. An operator now
                # sets one deliberately; until then the value is empty and
                # `meta_verify_token_is_usable` refuses the handshake in production.
                "",
                k_json,
                "tuvshok",
                magic
            ))
        else:
            # Magic token байхгүй бол нөхөх
            cursor.execute("SELECT client_magic_token FROM pages WHERE page_id = ?", (DEFAULT_PAGE_ID,))
            m_row = cursor.fetchone()
            if not m_row or not m_row[0]:
                cursor.execute("UPDATE pages SET client_magic_token = ? WHERE page_id = ?", (secrets.token_urlsafe(24), DEFAULT_PAGE_ID))

        # URL маягийн буруу page_id-тай (жишээ нь https://...) хуудсуудыг цэвэрлэх
        try:
            cursor.execute("SELECT page_id FROM pages WHERE page_id LIKE '%/%'")
            for (old_id,) in cursor.fetchall():
                new_id = sanitize_page_id(old_id)
                if new_id and new_id != old_id:
                    cursor.execute("UPDATE OR IGNORE pages SET page_id = ? WHERE page_id = ?", (new_id, old_id))
                    cursor.execute("UPDATE OR IGNORE registrations SET page_id = ? WHERE page_id = ?", (new_id, old_id))
                    cursor.execute("UPDATE OR IGNORE messages SET page_id = ? WHERE page_id = ?", (new_id, old_id))
                    # E-01: `UPDATE OR IGNORE` silently skips a row when the rewritten
                    # (page_id, sender_id) already exists, which would leave that customer's
                    # session behind on the old page_id. Report instead of silently dropping.
                    cursor.execute("SELECT COUNT(*) FROM session_states WHERE page_id = ?", (old_id,))
                    pending = cursor.fetchone()[0]
                    cursor.execute("UPDATE OR IGNORE session_states SET page_id = ? WHERE page_id = ?", (new_id, old_id))
                    cursor.execute("SELECT COUNT(*) FROM session_states WHERE page_id = ?", (old_id,))
                    left = cursor.fetchone()[0]
                    if left:
                        logger.warning(
                            f"page_id sanitisation left {left} of {pending} session rows on {old_id!r}: "
                            f"the rewritten identity already exists on {new_id!r}. Review manually."
                        )
        except Exception as e:
            logger.error(f"Migration page_id sanitization error: {e}")

        conn.commit()
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. `init_db` runs at startup in every
        # process, so a connection leaked here is leaked before the app can serve anything.
    finally:
        conn.close()

# ----------------- AUTHENTICATION & RBAC SESSIONS -----------------
def _is_vercel_ephemeral_sqlite() -> bool:
    return bool(os.getenv("VERCEL")) and not bool(os.getenv("DATABASE_URL", "").strip())


def _serverless_session_secret() -> bytes:
    raw = (
        os.getenv("SESSION_SECRET")
        or os.getenv("APP_SECRET_KEY")
        or os.getenv("GEMINI_API_KEY")
        or "gerege-vercel-ephemeral-v1"
    ).strip()
    return raw.encode("utf-8")


def _mint_serverless_token(role: str, page_id: Optional[str], exp_ts: int) -> str:
    import base64
    import hmac as _hmac
    body = json.dumps({"r": role, "p": page_id, "e": exp_ts, "n": secrets.token_hex(6)}, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(body).decode("ascii").rstrip("=")
    sig = _hmac.new(_serverless_session_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()[:32]
    return f"gsv1.{b64}.{sig}"


def _verify_serverless_token(token: str) -> Optional[Dict[str, Any]]:
    import base64
    import hmac as _hmac
    import time as _time
    if not token or not token.startswith("gsv1."):
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    _, b64, sig = parts
    expected = _hmac.new(_serverless_session_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()[:32]
    if not _hmac.compare_digest(sig, expected):
        return None
    try:
        padded = b64 + "=" * (-len(b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        if int(data.get("e", 0)) < int(_time.time()):
            return None
        return {
            "session_token": token,
            "role": data.get("r", "client"),
            "page_id": data.get("p"),
            "revoked": 0,
        }
    except Exception:
        return None


def create_session(role: str, page_id: Optional[str] = None, hours: int = 72, ip_address: Optional[str] = None) -> str:
    """Шинэ нэвтрэлтийн сесс үүсгэх"""
    expires_at = datetime.utcnow() + timedelta(hours=hours)
    if _is_vercel_ephemeral_sqlite():
        import calendar
        exp_ts = int(calendar.timegm(expires_at.timetuple()))
        token = _mint_serverless_token(role, page_id, exp_ts)
    else:
        token = secrets.token_urlsafe(32)
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO sessions (session_token, role, page_id, revoked, ip_address, expires_at)
            VALUES (?, ?, ?, 0, ?, ?)
        """, (token, role, page_id, ip_address, expires_at.strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    return token

def get_session(token: str) -> Optional[Dict[str, Any]]:
    """Сесс хүчинтэй эсэхийг шалгах (Хугацаа дууссан эсвэл цуцлагдсан бол None буцаана)"""
    if not token:
        return None
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT session_token, role, page_id, revoked, created_at, expires_at
            FROM sessions
            WHERE session_token = ?
        """, (token,))
        row = cursor.fetchone()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    if row:
        d = dict(row)
        if int(d.get("revoked") or 0) != 0:
            return None
        exp = str(d.get("expires_at") or "")
        if exp and exp <= datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"):
            return None
        return d
    if _is_vercel_ephemeral_sqlite() and token.startswith("gsv1."):
        return _verify_serverless_token(token)
    return None

def revoke_session(token: str) -> bool:
    """Сессийг хүчингүй болгох (Revocation audit trail хадгална)"""
    if not token:
        return False
    conn = get_connection()
    try:
        cursor = conn.cursor()
        now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        cursor.execute("""
            UPDATE sessions
            SET revoked = 1, revoked_at = ?
            WHERE session_token = ?
        """, (now_str, token))
        changed = cursor.rowcount > 0
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    return changed

def revoke_all_page_sessions(page_id: str) -> int:
    """Тухайн салбарын бүх идэвхтэй сессийг хүчингүй болгох (Нууц үг солих эсвэл салбар устгах үед)"""
    if not page_id:
        return 0
    conn = get_connection()
    try:
        cursor = conn.cursor()
        now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        cursor.execute("""
            UPDATE sessions
            SET revoked = 1, revoked_at = ?
            WHERE page_id = ? AND COALESCE(revoked, 0) = 0
        """, (now_str, str(page_id)))
        count = cursor.rowcount
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    return count

def delete_session(token: str):
    """Гарах (Logout — сессийг revoke хийнэ)"""
    revoke_session(token)

def authenticate_admin(password: str) -> bool:
    """Супер Админы нууц үгийг шалгах (Production болон ADMIN_PASSWORD тохируулсан үед анхдагч нууц үгийг бүрэн хаана)"""
    env_pw = os.getenv("ADMIN_PASSWORD", "").strip()
    p = (password or "").strip()
    if not p:
        return False
    if env_pw:
        return secrets.compare_digest(p, env_pw)
    # Production эсвэл STRICT_SECURITY горимд ADMIN_PASSWORD тохируулаагүй бол fail-closed (False) буцаана
    if (
        os.getenv("ENV", "").strip().lower() in ("production", "prod")
        or os.getenv("STRICT_SECURITY", "").strip().lower() in ("1", "true", "yes")
        or os.getenv("DISABLE_DEFAULT_ADMIN_PASSWORD", "").strip().lower() in ("1", "true", "yes")
    ):
        return False
    return secrets.compare_digest(p, DEFAULT_ADMIN_PASSWORD) or secrets.compare_digest(p.lower(), DEFAULT_ADMIN_PASSWORD.lower())


def _lock_already_held_exceptions() -> tuple:
    """
    Exception types raised when the `notification_locks` primary key rejects a duplicate.

    SQLite raises `sqlite3.IntegrityError`; psycopg2 raises `errors.UniqueViolation`
    (which is *not* a subclass of the DB-API `IntegrityError` alias). Both are matched so
    the duplicate path behaves identically on the two dialects. Resolved lazily so
    psycopg2 stays an optional import on SQLite-only deployments.
    """
    types: list[type] = [sqlite3.IntegrityError]
    try:
        from sqlalchemy.exc import IntegrityError as SAIntegrityError

        types.append(SAIntegrityError)
    except Exception:  # pragma: no cover - sqlalchemy is a hard dependency in practice
        pass
    try:
        import psycopg2.errors

        types.append(psycopg2.errors.UniqueViolation)
    except Exception:
        pass
    return tuple(types)


_LOCK_ALREADY_HELD = _lock_already_held_exceptions()


def claim_notification_lock(
    idempotency_key: str,
    channel: str = "any",
    ttl_seconds: Optional[int] = None,
    page_id: Optional[str] = None,
) -> bool:
    """
    Давхар мэдэгдэл болон хуваарьт ажил давхардахаас сэргийлэх атомик түгжээ.
    Хэрэв `ttl_seconds` өгөгдсөн бөгөөд өмнөх түгжээний хугацаа дууссан бол шинэчилж түгжинэ.
    """
    if not idempotency_key:
        return True
    key_clean = idempotency_key.strip()
    now_utc = datetime.utcnow()
    now_str = now_utc.strftime("%Y-%m-%d %H:%M:%S")
    exp_str = (now_utc + timedelta(seconds=ttl_seconds)).strftime("%Y-%m-%d %H:%M:%S") if ttl_seconds else None

    conn = get_connection()
    cursor = conn.cursor()
    try:
        if ttl_seconds:
            cursor.execute(
                "DELETE FROM notification_locks WHERE idempotency_key = ? AND expires_at IS NOT NULL AND expires_at < ?",
                (key_clean, now_str),
            )
        cursor.execute(
            "INSERT INTO notification_locks (idempotency_key, channel, expires_at) VALUES (?, ?, ?)",
            (key_clean, channel, exp_str),
        )
        conn.commit()
        return True
    except _LOCK_ALREADY_HELD:
        # The primary key rejected the insert: another caller already holds the lock.
        # This is the *expected* duplicate path, not an error.
        conn.rollback()
        return False
    except Exception as exc:
        # Anything else (connection lost, schema missing, disk full) must not be reported
        # as "already claimed" — that would silently drop a notification the caller
        # believed was handled. Surface it so the caller can decide, and log loudly.
        conn.rollback()
        logger.error(f"claim_notification_lock failed for {key_clean!r}: {exc}")
        raise
    finally:
        conn.close()


class AuditLogWriteError(RuntimeError):
    """A mandated audit event could not be persisted.

    E-02 Phase 11 (R17). Before this existed, audit failures were indistinguishable
    from a bug in the endpoint: a caller that had already committed its business
    write would surface the raw exception, and the HTTP layer would answer 500
    "Internal server error" — which says the *operation* failed when in fact it
    succeeded and only its audit record was lost. That is the worst of both worlds:
    a false failure report and a missing audit trail.

    This exception carries the action and the fact that the write already
    committed, so callers can report precisely that.
    """

    def __init__(self, action: str, original: BaseException):
        self.action = action
        self.original = original
        super().__init__(
            f"audit event {action!r} could not be recorded: {type(original).__name__}: {original}"
        )


def record_audit_log(
    action: str,
    page_id: Optional[str] = None,
    actor_role: Optional[str] = None,
    actor_id: Optional[str] = None,
    resource_type: Optional[str] = None,
    resource_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> int:
    """Аюулгүй байдал, эрхийн өөрчлөлт болон AI Tool дуудлагын аудит лог бичих

    The parameter names are `resource_type`/`resource_id`. They match the columns of
    `audit_logs` and the other eight call sites in this codebase; `target_type`/
    `target_id` were never accepted by this function (E-02 Phase 11, R17).

    Raises `AuditLogWriteError` — never a bare driver exception — so a caller can
    tell "the audit write failed" apart from every other failure, and the connection
    is always closed.

    E-03 (Phase 12 finding F-A). `get_connection()` used to be called OUTSIDE this
    try. When acquisition itself failed — PostgreSQL "too many clients", pool
    exhaustion, a mid-failover refusal — the raw driver exception escaped untyped,
    `_audit_or_report` caught only `AuditLogWriteError`, and the endpoint answered
    the framework's bare 500 "Internal server error" *after the business write had
    already committed*. That is the exact R17 signature this function exists to
    prevent, so acquisition is now inside the protected region: every failure of
    the audit path, including failing to reach the database at all, arrives at the
    caller as the one explicit contract.
    """
    conn = None
    try:
        # Inside the try on purpose — see the note above.
        conn = get_connection()
        cursor = conn.cursor()
        details_str = json.dumps(details or {}, ensure_ascii=False)
        cursor.execute(
            """
            INSERT INTO audit_logs (page_id, actor_role, actor_id, action, resource_type, resource_id, details_json, ip_address)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (page_id, actor_role, actor_id, action, resource_type, str(resource_id) if resource_id is not None else None, details_str, ip_address),
        )
        log_id = cursor.lastrowid or 0
        conn.commit()
        return log_id
    except Exception as exc:
        # Roll back and surface a typed failure. `close()` releases the write lock, but
        # an explicit rollback is cheap and does not depend on that (measured in Phase 10:
        # an *unclosed* connection blocks every later SQLite writer).
        #
        # `conn` may be None if acquisition itself failed; there is then nothing to roll
        # back, and the original acquisition error is still the documented cause.
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        raise AuditLogWriteError(action, exc) from exc
    finally:
        # Cleanup must be unconditional *and* safe: a connection that was never acquired
        # must not turn a typed audit failure into an AttributeError at this boundary.
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def list_audit_logs(page_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        if page_id:
            cursor.execute("SELECT * FROM audit_logs WHERE page_id = ? ORDER BY id DESC LIMIT ?", (str(page_id), limit))
        else:
            cursor.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,))
        rows = [dict(r) for r in cursor.fetchall()]
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return rows


def delete_customer_data(page_id: str, sender_id: Optional[str] = None, phone: Optional[str] = None) -> Dict[str, int]:
    """Хэрэглэгчийн хувийн мэдээлэл ба санах ойг устгах (Privacy Policy 'Бүртгэл устгах' эрх)"""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        deleted = {"registrations": 0, "memories": 0, "messages": 0}
        if sender_id:
            cursor.execute("DELETE FROM user_memories WHERE page_id = ? AND user_id = ?", (str(page_id), str(sender_id)))
            deleted["memories"] += max(0, cursor.rowcount)
            cursor.execute("DELETE FROM registrations WHERE page_id = ? AND sender_id = ?", (str(page_id), str(sender_id)))
            deleted["registrations"] += max(0, cursor.rowcount)
            cursor.execute("DELETE FROM messages WHERE page_id = ? AND sender_id = ?", (str(page_id), str(sender_id)))
            deleted["messages"] += max(0, cursor.rowcount)
            cursor.execute("DELETE FROM session_states WHERE page_id = ? AND sender_id = ?", (str(page_id), str(sender_id)))
        if phone:
            cursor.execute("DELETE FROM registrations WHERE page_id = ? AND phone = ?", (str(page_id), str(phone)))
            deleted["registrations"] += max(0, cursor.rowcount)
            cursor.execute("DELETE FROM user_memories WHERE page_id = ? AND phone = ?", (str(page_id), str(phone)))
            deleted["memories"] += max(0, cursor.rowcount)
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    return deleted


def get_lead_by_id(lead_id: int) -> Optional[Dict[str, Any]]:
    """Бүртгэлийг ID-аар нь авч салбарын харьяаллыг (page_id) шалгах"""
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM registrations WHERE id = ?", (lead_id,))
        row = cursor.fetchone()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return dict(row) if row else None


def get_appointment_by_id(appointment_id: int) -> Optional[Dict[str, Any]]:
    """Цаг захиалгыг ID-аар нь авч салбарын харьяаллыг (page_id) шалгах"""
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM appointments WHERE id = ?", (appointment_id,))
        row = cursor.fetchone()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return dict(row) if row else None

def sanitize_page_id(page_id: str) -> str:
    """URL эсвэл буруу форматаар орж ирсэн хуудасны ID-г найдвартай цэвэрлэх"""
    p = str(page_id or "").strip()
    if "/" in p:
        parts = [s for s in p.rstrip("/").split("/") if s]
        if parts:
            p = parts[-1]
    import re
    cleaned = re.sub(r'[^a-zA-Z0-9_\-]', '_', p).strip('_')
    return cleaned or ("page_" + secrets.token_hex(4))

def sql_lower_trim(value: str) -> str:
    """
    Evaluate `LOWER(TRIM(?))` on the authoritative connection.

    E-02 Phase 4.1. The account throttle must key on the same comparison the login query makes.
    Re-implementing that comparison in Python is not equivalent: `str.casefold()` folds `ß` to
    `ss`, which neither SQLite nor PostgreSQL does, and SQLite's `LOWER` is ASCII-only while
    PostgreSQL's is Unicode-aware and locale-dependent. Asking the database keeps the two in
    step by construction and on every engine.

    Returns the trimmed, lower-cased value exactly as the engine produces it.
    """
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT LOWER(TRIM(?))", (value,))
        row = cursor.fetchone()
        result = row[0] if row else ""
        return "" if result is None else str(result)
    finally:
        conn.close()


def resolve_canonical_account(identifier: str) -> Optional[str]:
    """
    Resolve a login identifier to the canonical account id (`pages.page_id`), or None.

    E-02 Phase 4.1, finding A. The login lookup accepts `client_username` OR `page_id`, so an
    account reachable through both had two independent failure budgets: 20 failures on the
    username left the page_id alias free to start again. The throttle now keys on the resolved
    account rather than on whatever spelling the client submitted, so every supported alias
    consumes one budget.

    `page_id` is the primary key of `pages`, so it is the natural canonical identity: stable,
    unique, and not user-editable through the login form. It is only ever used as *input* to a
    keyed digest, never written to the store in plaintext.

    Returns None for identifiers that match no active account — the caller must then fall back
    to keying on the normalized identifier, so unknown accounts stay protected and unsupported
    identifiers keep an independent budget.

    Never merges unrelated accounts: one row is returned, and a duplicate username (the schema
    has no unique constraint on `client_username`) is resolved deterministically to the lowest
    `page_id`; `canonical_resolution_is_ambiguous()` reports that case.
    """
    if not identifier:
        return None
    ident = str(identifier).strip()
    if not ident:
        return None

    conn = get_connection()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        # Same predicates as the login query, minus the magic-token branch: a magic token is
        # a full credential, so it is not an account-guessing alias and is deliberately not
        # folded into the canonical identity here.
        cursor.execute(
            """
            SELECT page_id FROM pages
            WHERE (LOWER(TRIM(client_username)) = LOWER(?) OR LOWER(TRIM(page_id)) = LOWER(?))
              AND is_active = 1
            ORDER BY page_id
            LIMIT 1
            """,
            (ident, ident),
        )
        row = cursor.fetchone()
        if not row:
            return None
        value = row["page_id"] if isinstance(row, sqlite3.Row) else row[0]
        return str(value) if value is not None else None
    finally:
        conn.close()


def canonical_resolution_is_ambiguous(identifier: str) -> bool:
    """
    True when one identifier matches more than one active account.

    `pages.client_username` carries a non-unique index, so duplicates are possible even though
    the admin UI does not create them. Reporting the ambiguity lets the throttle and the tests
    be explicit rather than silently picking a row: a duplicate means two tenants already share
    a login name, and the honest response is to make that visible, not to merge their budgets
    silently or to pretend the question does not exist.
    """
    if not identifier:
        return False
    ident = str(identifier).strip()
    if not ident:
        return False

    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            SELECT COUNT(*) FROM pages
            WHERE (LOWER(TRIM(client_username)) = LOWER(?) OR LOWER(TRIM(page_id)) = LOWER(?))
              AND is_active = 1
            """,
            (ident, ident),
        )
        row = cursor.fetchone()
        return bool(row and int(row[0]) > 1)
    finally:
        conn.close()


def authenticate_client_detailed(identifier: str, password: Optional[str] = None) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Харилцагчийн нэвтрэлтийг нарийвчлан шалгаж, тодорхой алдааны тайлбар буцаах"""
    if not identifier:
        return None, "Байгууллагын нэвтрэх нэр эсвэл шууд холбоос оруулна уу."
    ident = identifier.strip()
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        # 1. 1-товчлуурт Magic Token-оор шалгах
        cursor.execute("SELECT * FROM pages WHERE client_magic_token = ? AND is_active = 1", (ident,))
        row = cursor.fetchone()
        if row:
            return dict(row), None

        # 2. Username эсвэл Page ID-аар хайх (Case-insensitive)
        #
        # E-02 Phase 4.2, audit B. `pages.client_username` has only a non-unique index, so the
        # schema permits two tenants sharing one login name. Without an ORDER BY this `fetchone()`
        # returned whichever row the engine produced first — in practice rowid order — while
        # `resolve_canonical_account()` (which the account throttle keys on) deliberately picks
        # the LOWEST page_id. The two could therefore disagree: the throttle charged one tenant
        # while another tenant authenticated. Measured before the fix: the account the throttle
        # charged could not log in with its own correct password.
        #
        # The ORDER BY makes authentication select exactly what the resolver selects, so the
        # counter and the authenticated identity are the same account by construction. Which of
        # two colliding tenants wins is still arbitrary from a product standpoint — that needs a
        # schema decision (a unique constraint) and is not made here; the point is that the
        # choice is deterministic and identical in both places.
        cursor.execute("""
            SELECT * FROM pages 
            WHERE (LOWER(TRIM(client_username)) = LOWER(?) OR LOWER(TRIM(page_id)) = LOWER(?)) 
              AND is_active = 1
            ORDER BY page_id
            LIMIT 1
        """, (ident, ident))
        row = cursor.fetchone()
        if not row:
            # E-02 Phase 4: no account means no password to check, which would return in ~6 ms
            # instead of ~38 ms and disclose which tenant names exist. Spend the same work on a
            # throwaway credential first.
            dummy_password_verify(password)
            return None, f"'{ident}' нэртэй харилцагчийн салбар олдсонгүй. Админ самбараас нэрээ шалгана уу."

        p_dict = dict(row)
        stored_hash = p_dict.get("client_password_hash")
        salt = p_dict.get("client_salt")

        if not stored_hash or not salt:
            # Same equalisation: this branch is only reachable for a REAL account, so without it
            # "exists but unconfigured" would answer faster than "exists with a password".
            dummy_password_verify(password)
            return None, f"'{p_dict.get('name')}' салбарт одоогоор нууц үг хадгалаагүй байна. Админ самбарын 'Хандалт' цонхноос шинэ нууц үг хадгалж өгөх эсвэл Magic Link-ээр орно уу."

        if not password or not password.strip():
            # verify_password() also returns early on an empty password, so equalise here too.
            dummy_password_verify(password)
            return None, "Нууц үгээ оруулна уу."

        if verify_password(password.strip(), stored_hash, salt):
            return p_dict, None
        else:
            return None, "Нууц үг буруу байна! Нүдний дүрс 👁️ дээр даран нууц үгээ шалгана уу."
        # Phase 55 (F-55-1): released in a `finally`, and the six hand-written `conn.close()`
        # calls are gone. This function has four refusal branches and two success paths, and
        # each used to remember the close by hand; an exception raised anywhere - a bad
        # parameter type reaching SQL, say - skipped all six. The last of them was also the
        # only statement in an `else:` branch, which is why this wrap reaches to the end of
        # the function rather than stopping at the final close.
    finally:
        conn.close()

def authenticate_client(identifier: str, password: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Харилцагчийн нэвтрэлтийг шалгах"""
    client, _ = authenticate_client_detailed(identifier, password)
    return client

class CredentialConflictError(ValueError):
    """
    A requested login username is already owned by a different tenant.

    E-02 Phase 6, R10. Raised by `set_client_credentials` instead of performing the update.

    Why an exception and not a silent no-op: the previous implementation matched on
    `LOWER(client_username)` with no tenant scope, so tenant B setting a username that tenant A
    already used rewrote **tenant A's row** — its password hash, salt, and magic token — while
    leaving tenant B's own row untouched. One admin action became a cross-tenant account
    takeover (tenant A's old password stopped working; tenant B's new one authenticated *as*
    tenant A). Silently declining would still leave the caller believing the update succeeded,
    so the failure is explicit and mapped to a 409 by the API layer.

    Attributes:
        username: the requested username, so callers can name it without parsing the message.
    """

    def __init__(self, message: str, username: str = "") -> None:
        super().__init__(message)
        self.username = username


def set_client_credentials(page_id: str, username: str, password: Optional[str] = None) -> Dict[str, str]:
    """
    Харилцагчийн нэвтрэх нэр, нууц үг, шууд орох Magic холбоос шинэчлэх

    Sets the login username, password and magic token for exactly one page.

    E-02 Phase 6, R10. Two independent defects were fixed here:

    1. **Tenant-unscoped write predicate.** The statement was
       ``WHERE page_id = ? OR page_id = ? OR LOWER(client_username) = LOWER(?)``. The third
       disjunct had no tenant scope, so setting a username that another tenant already used
       updated *that other tenant's row*. The username branch is gone: a credential write is
       addressed by `page_id` and by nothing else. (The old branch existed so that a caller who
       passed a username as the page id would still find its row; that is now resolved
       explicitly, below, and never by overwriting somebody else.)

    2. **Ambiguous duplicate usernames.** Login, the account throttle, and
       `resolve_canonical_account` all treat `LOWER(TRIM(client_username))` as the identity.
       Two rows sharing one normalized username therefore make "who does this name mean?"
       ambiguous, and the entire system has to disambiguate by `ORDER BY page_id LIMIT 1`. A
       write path that can create that state is a defect, so it now raises
       `CredentialConflictError` instead.

    Accepted: a username already owned by the *same* tenant (i.e. its current value, a
    case/whitespace variant of it, or its `page_id`). Only a collision with a **different**
    tenant is refused.

    Raises:
        CredentialConflictError: the username belongs to another tenant, or is that tenant's
            `page_id` (which is also a login identifier).
        ValueError: `page_id` is blank.

    Returns:
        ``{"username", "magic_token"}`` as before. The magic token is regenerated on every
        call, and the page's sessions are revoked — unchanged from the previous behaviour.
    """
    # Phase 55 (F-55-7). `username`, `page_id` and `password` are all declared `str`, and all
    # three were `.strip()`ed unguarded, so a caller that passed a number raised
    # AttributeError out of the write path - measured live as an HTTP 500 from
    # POST /api/pages/{id}/credentials with {"password": 12345}. Coerced here rather than only
    # at the HTTP boundary because `repositories/tenant_repo.py` reaches this function too, and
    # the lowest common layer is the one that has to hold.
    u_clean = str(username).strip() if username is not None else ""
    p_clean = str(page_id).strip() if page_id is not None else ""
    if not p_clean:
        raise ValueError("page_id is required")
    clean_pid = sanitize_page_id(p_clean)

    conn = get_connection()
    try:
        cursor = conn.cursor()

        # Resolve the target row first: a credential write must address exactly one tenant.
        # `p_clean` is the authoritative id; `clean_pid` is accepted as a convenience because
        # that is what the caller sees when the id needed sanitizing.
        cursor.execute(
            "SELECT page_id FROM pages WHERE page_id = ?", (p_clean,)
        )
        row = cursor.fetchone()
        owner_page_id = row[0] if row else None
        if owner_page_id is None:
            cursor.execute("SELECT page_id FROM pages WHERE page_id = ?", (clean_pid,))
            row = cursor.fetchone()
            owner_page_id = row[0] if row else None

        # The two old call shapes that must keep working:
        #   * callers that never created the page row (the login flow treats a missing page as
        #     "no such tenant", so this is not a security boundary, but changing it would alter
        #     documented behaviour) -> fall back to the old two-id address;
        #   * callers that pass the *username* as the page id -> resolve it, but only when it
        #     is unambiguous, so this can never pick a tenant arbitrarily.
        if owner_page_id is None:
            cursor.execute(
                "SELECT page_id FROM pages WHERE page_id IN (?, ?) ORDER BY page_id LIMIT 1",
                (p_clean, clean_pid),
            )
            row = cursor.fetchone()
            owner_page_id = row[0] if row else None
        if owner_page_id is None and u_clean:
            cursor.execute(
                "SELECT page_id FROM pages "
                "WHERE LOWER(TRIM(client_username)) = LOWER(TRIM(?)) OR LOWER(TRIM(page_id)) = LOWER(TRIM(?)) "
                "ORDER BY page_id LIMIT 2",
                (u_clean, u_clean),
            )
            candidates = [r[0] for r in cursor.fetchall()]
            if len(candidates) == 1:
                owner_page_id = candidates[0]

        # `page_id` is itself a login identifier (`authenticate_client_detailed` matches
        # `LOWER(TRIM(page_id))`), so a username equal to *another* tenant's page_id recreates
        # exactly the ambiguity R10 is about, through the other door. Refuse it too when we
        # know which tenant we are writing (owner_page_id is None means "no row yet", in which
        # case the generic check below already covers it).
        if u_clean and owner_page_id is not None:
            cursor.execute(
                "SELECT page_id FROM pages WHERE LOWER(TRIM(page_id)) = LOWER(TRIM(?)) "
                "AND page_id <> ?",
                (u_clean, owner_page_id),
            )
            if cursor.fetchall():
                raise CredentialConflictError(
                    "Энэ нэвтрэх нэрийг өөр харилцагч ашиглаж байна. Өөр нэр сонгоно уу.",
                    username=u_clean,
                )

        # Ownership check for the requested username. Same normalization as login, so the
        # uniqueness rule is the one the authentication path actually relies on.
        if u_clean:
            if owner_page_id is not None:
                cursor.execute(
                    "SELECT page_id FROM pages WHERE LOWER(TRIM(client_username)) = LOWER(TRIM(?)) "
                    "AND page_id <> ?",
                    (u_clean, owner_page_id),
                )
                clash = [r[0] for r in cursor.fetchall()]
            else:
                cursor.execute(
                    "SELECT page_id FROM pages WHERE LOWER(TRIM(client_username)) = LOWER(TRIM(?)) "
                    "OR LOWER(TRIM(page_id)) = LOWER(TRIM(?))",
                    (u_clean, u_clean),
                )
                clash = [r[0] for r in cursor.fetchall()]
            if clash:
                raise CredentialConflictError(
                    "Энэ нэвтрэх нэрийг өөр харилцагч ашиглаж байна. Өөр нэр сонгоно уу.",
                    username=u_clean,
                )

        magic_token = secrets.token_urlsafe(24)

        if owner_page_id is not None:
            if password:
                pw_hash, salt = hash_password(str(password).strip())
                cursor.execute(
                    "UPDATE pages SET client_username = ?, client_password_hash = ?, "
                    "client_salt = ?, client_magic_token = ? WHERE page_id = ?",
                    (u_clean, pw_hash, salt, magic_token, owner_page_id),
                )
            else:
                cursor.execute(
                    "UPDATE pages SET client_username = ?, client_magic_token = ? WHERE page_id = ?",
                    (u_clean, magic_token, owner_page_id),
                )
        elif password:
            # No row to address: the username is provably unused (checked above), so create the
            # tenant row rather than performing a zero-row UPDATE that reported success.
            pw_hash, salt = hash_password(password.strip())
            cursor.execute(
                "INSERT INTO pages (page_id, client_username, client_password_hash, client_salt, "
                "client_magic_token, name, category) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (clean_pid, u_clean, pw_hash, salt, magic_token, clean_pid, "general"),
            )
            owner_page_id = clean_pid
        else:
            # Nothing to address and no password: preserve the old no-op-and-report-success
            # contract for a magic-token-only call, without creating a half-built tenant.
            conn.commit()
            return {"username": u_clean, "magic_token": magic_token}

        conn.commit()
    except Exception as exc:
        # E-02 Phase 8 (R10). The SELECT checks above are an optimisation, not the guarantee:
        # they run under READ COMMITTED (PostgreSQL) or per-connection deferred transactions
        # (SQLite), so two concurrent claimants can both pass them. The unique index
        # `uq_pages_client_username_norm` is what actually decides the winner, and this is
        # where its verdict is translated back into the same controlled conflict the
        # sequential path returns.
        #
        # Roll back first, unconditionally: a losing claimant may already have written part
        # of its own row (the UPDATE sets username, hash, salt and magic token), and leaving
        # that half-applied would mutate a tenant's credentials on a rejected operation.
        try:
            conn.rollback()
        except Exception:
            pass
        if _is_username_uniqueness_violation(exc):
            raise CredentialConflictError(
                "Энэ нэвтрэх нэрийг өөр харилцагч ашиглаж байна. Өөр нэр сонгоно уу.",
                username=u_clean,
            ) from exc
        # Anything else is a real database failure. It must not be disguised as a 409: a
        # caller told "someone else owns that name" would retry with a different name and
        # never learn the database is broken.
        raise
    finally:
        conn.close()

    try:
        revoke_all_page_sessions(p_clean)
        if clean_pid != p_clean:
            revoke_all_page_sessions(clean_pid)
    except Exception:
        pass
    return {"username": u_clean, "magic_token": magic_token}


def _is_username_uniqueness_violation(exc: BaseException) -> bool:
    """
    True only for a uniqueness violation on the username index.

    Narrow on purpose, in both directions:

      * it must not catch an unrelated `IntegrityError` (foreign key, NOT NULL, another
        unique constraint) — mapping those to "username taken" would hide a real defect and
        send the caller down the wrong path;
      * it must recognise the violation through whichever adapter is in play, which is why
        the index name is matched in the error text as well as the SQLSTATE. PostgreSQL
        reports 23505 on `uq_pages_client_username_norm`; SQLite reports a plain
        `sqlite3.IntegrityError` naming the index as `UNIQUE constraint failed: index
        'uq_pages_client_username_norm'`.

    `core.db_engine.PostgresCompatCursor` re-raises psycopg2 errors unwrapped, so the
    SQLSTATE is available; the class-name check keeps this working if a future adapter
    wraps them instead.
    """
    from core.username_uniqueness import USERNAME_UNIQUE_INDEX

    text = str(exc)
    if USERNAME_UNIQUE_INDEX not in text:
        return False
    sqlstate = getattr(exc, "pgcode", None) or getattr(exc, "sqlstate", None)
    if sqlstate:
        return sqlstate == "23505"
    # No SQLSTATE (SQLite, or a wrapped driver error): the index name is the discriminator,
    # and it is only ever raised by this one constraint.
    return "unique" in text.lower() or "duplicate key" in text.lower()


def update_page_google_sheets(page_id: str, sheets_url: str) -> bool:
    """Хуудасны Google Sheets холбоосыг шинэчлэх"""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE pages 
            SET google_sheets_url = ?
            WHERE page_id = ?
        """, (sheets_url.strip(), page_id))
        # Phase 55 (F-55-1): released in a `finally`, and `rowcount` is read BEFORE the close
        # rather than after it. Reading a cursor attribute of a closed connection happens to work
        # on sqlite3 and is not something to depend on - and Phase 54 made this return value
        # load-bearing, because the handler reports `written` from it.
        # Phase 54: `True` unconditionally, so the sheets endpoint could not report a failed write.
        written = cursor.rowcount > 0
        conn.commit()
    finally:
        conn.close()
    return written

def update_page_gemini_key(page_id: str, gemini_key: str, monthly_limit: Optional[int] = None) -> bool:
    """Харилцагчийн хувийн Gemini API түлхүүр болон лимитийг шинэчлэх"""
    from core.field_crypto import encrypt_secret
    stored_key = encrypt_secret(gemini_key.strip())
    conn = get_connection()
    try:
        cursor = conn.cursor()
        if monthly_limit is not None:
            cursor.execute("""
                UPDATE pages 
                SET gemini_api_key = ?, monthly_token_limit = ?
                WHERE page_id = ?
            """, (stored_key, monthly_limit, page_id))
        else:
            cursor.execute("""
                UPDATE pages 
                SET gemini_api_key = ?
                WHERE page_id = ?
            """, (stored_key, page_id))
        # Phase 55 (F-55-1): released in a `finally`, and `rowcount` read before the close - see
        # the same note on `update_page_google_sheets`. This writer holds a tenant's own API key,
        # so a lock leaked here would stall every other write behind it.
        written = cursor.rowcount > 0
        conn.commit()
    finally:
        conn.close()
    # Phase 54 (F-54-1): this returned `True` unconditionally, so a caller could not tell a
    # write from a no-op - which is how `POST /api/pages/{page_id}/gemini_key` answered
    # "амжилттай шинэчлэгдлээ" for a page id that does not exist. No test calls this function
    # directly (measured), and its one caller is that handler.
    return written

def reserve_page_tokens(page_id: str, amount: int) -> bool:
    """Atomically admit a turn against this branch's remaining token budget."""
    if amount <= 0:
        raise ValueError("A positive token reservation is required")
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE pages SET tokens_used = COALESCE(tokens_used, 0) + ?
            WHERE page_id = ? AND is_active = 1
            AND COALESCE(tokens_used, 0) + ? <= monthly_token_limit
        """, (amount, page_id, amount))
        admitted = cursor.rowcount == 1
        conn.commit()
        return admitted
    finally:
        conn.close()


def increment_page_tokens(page_id: str, tokens: int) -> int:
    """Токен ашиглалтыг нэмэгдүүлж тооцох"""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE pages 
            SET tokens_used = COALESCE(tokens_used, 0) + ?
            WHERE page_id = ?
        """, (tokens, page_id))
        cursor.execute("SELECT tokens_used, monthly_token_limit FROM pages WHERE page_id = ?", (page_id,))
        row = cursor.fetchone()
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return row[0] if row else 0

# ----------------- PAGES / TENANTS CRUD -----------------
def public_knowledge(raw):
    """Keep integration credentials and delivery metadata out of catalog responses."""
    try:
        catalog = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, RecursionError):
        return {}
    if not isinstance(catalog, dict):
        return {}
    return {k: v for k, v in catalog.items() if k != "_integrations"}


def _sanitize_page_secrets(d: Dict[str, Any], include_magic_token: bool = False) -> Dict[str, Any]:
    """Нууц токенуудыг зөвхөн masked хэлбэрээр үлдээж, жинхэнэ утгуудыг dict-ээс бүрэн устгах"""
    if "knowledge_json" in d:
        raw = d["knowledge_json"]
        catalog = public_knowledge(raw)
        d["knowledge_json"] = json.dumps(catalog, ensure_ascii=False) if isinstance(raw, str) else catalog
    d["has_custom_gemini_key"] = bool(d.get("gemini_api_key"))
    d["has_password"] = bool(d.get("client_password_hash"))
    d["has_page_token"] = bool(d.get("page_access_token"))
    d["has_qpay"] = bool(d.get("qpay_username") and d.get("qpay_password"))
    d["has_bot_token"] = bool(d.get("telegram_bot_token"))
    d["page_access_token_masked"] = mask_secret(d.get("page_access_token"), 6, 4)
    d["gemini_api_key_masked"] = mask_secret(d.get("gemini_api_key"), 4, 4)
    d["qpay_password_masked"] = mask_secret(d.get("qpay_password"), 2, 2)
    d["telegram_bot_token_masked"] = mask_secret(d.get("telegram_bot_token"), 6, 4)
    # Phase 49 (F-49-2). `verify_token` itself is deliberately NOT masked: it is the value
    # an operator has to paste into the Meta/ManyChat webhook configuration, so hiding it
    # would make the dashboard's copy button useless. What the client cannot work out on its
    # own is whether the value carries any secrecy at all, so that judgement is made here by
    # the one function that owns the published-placeholder rule, and shipped as a boolean.
    # Without it `dashboard.html` had no way to warn that the token it was offering to copy
    # is printed in this repository and is refused in production. Environment-independent on
    # purpose: a published value is published in development too.
    try:
        from core.security import meta_verify_token_is_placeholder

        d["verify_token_is_placeholder"] = bool(
            meta_verify_token_is_placeholder(d.get("verify_token"))
        )
    except Exception:  # pragma: no cover - import cycle during early bootstrap
        d["verify_token_is_placeholder"] = False
    # Жинхэнэ нууц түлхүүрүүдийг устгах (API-аар хэзээ ч задрахгүй)
    d.pop("page_access_token", None)
    d.pop("gemini_api_key", None)
    d.pop("qpay_password", None)
    d.pop("telegram_bot_token", None)
    d.pop("client_password_hash", None)
    d.pop("client_salt", None)
    if not include_magic_token:
        d.pop("client_magic_token", None)
    return d

def get_all_pages(mask_secrets: bool = True, include_magic_token: bool = False) -> List[Dict]:
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM pages ORDER BY created_at ASC")
        rows = cursor.fetchall()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    
    result = []
    for r in rows:
        d = dict(r)
        try:
            from core.field_crypto import decrypt_secret
            for _sec_col in ("qpay_password", "telegram_bot_token", "gemini_api_key", "page_access_token"):
                if d.get(_sec_col):
                    d[_sec_col] = decrypt_secret(d[_sec_col])
        except Exception:
            pass
        d["has_custom_gemini_key"] = bool(d.get("gemini_api_key"))
        d["has_password"] = bool(d.get("client_password_hash"))
        if mask_secrets:
            _sanitize_page_secrets(d, include_magic_token=include_magic_token)
        result.append(d)
    return result

def get_page(page_id: str, mask_secrets: bool = False, include_magic_token: bool = False) -> Optional[Dict]:
    """
    Load one page by its `page_id`.

    E-02 Phase 6, R10. The query used to be
    ``WHERE page_id = ? OR LOWER(client_username) = LOWER(?)``. That second branch is not
    tenant-scoped: `get_page("alice")` returned whichever row happened to own the *username*
    `alice`, so any caller that reached this function with a value it believed was a page id
    received another tenant's configuration — including `gemini_api_key` when `mask_secrets`
    is False. Every caller in this repository passes a real `page_id` (a session's `page_id`,
    a path parameter, or `DEFAULT_PAGE_ID`), and magic-link tokens are resolved by their own
    dedicated query, so the username branch served no caller while creating a cross-tenant
    read. It is removed: this lookup is now by primary key only.
    """
    if not page_id:
        return None
    p_id = str(page_id).strip()
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM pages WHERE page_id = ?", (p_id,))
        row = cursor.fetchone()
        if not row and "/" in p_id:
            clean_id = sanitize_page_id(p_id)
            cursor.execute("SELECT * FROM pages WHERE page_id = ?", (clean_id,))
            row = cursor.fetchone()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    if not row:
        return None
    d = dict(row)
    try:
        from core.field_crypto import decrypt_secret
        for _sec_col in ("qpay_password", "telegram_bot_token", "gemini_api_key", "page_access_token"):
            if d.get(_sec_col):
                d[_sec_col] = decrypt_secret(d[_sec_col])
    except Exception:
        pass
    d["has_custom_gemini_key"] = bool(d.get("gemini_api_key"))
    d["has_password"] = bool(d.get("client_password_hash"))
    if mask_secrets:
        _sanitize_page_secrets(d, include_magic_token=include_magic_token)
    return d

def save_page(
    page_id: str,
    name: str,
    category: str = "general",
    page_access_token: str = "",
    verify_token: str = "",
    knowledge_json: str = "{}",
    gemini_api_key: str = "",
    monthly_token_limit: int = 100000,
    is_active: int = 1
) -> bool:
    """Insert one tenant, or update it without discarding what the caller omitted.

    Phase 49 (F-49-4). This is an upsert, and the columns did not agree on what an omitted
    value means. ``page_access_token`` and ``gemini_api_key`` used
    ``COALESCE(NULLIF(excluded.x, ''), pages.x)`` — empty preserves the stored value — while
    ``verify_token`` was ``excluded.verify_token``, so an upsert that did not mention it
    overwrote the stored secret with this function's default, which is the *published*
    placeholder. ``POST /api/pages`` is what the dashboard's "Тохиргоо хадгалах" button
    calls, and it sends only ``page_id``, ``name``, ``page_access_token`` and
    ``knowledge_json``. Measured against a running instance:

        before upsert  verify_token = 'real-49-verify-token-do-not-lose'
        after  upsert  verify_token = 'agent_verify_secret_token_123'

    Saving a page's settings therefore silently replaced its webhook secret with a string
    printed in this repository — and ``verify_manychat_webhook_secret`` then accepted that
    string as a credential (F-49-1). ``verify_token`` now preserves like the other two
    secrets, and a masked value echoed back by a client is cleared to "" (preserve) rather
    than stored literally, which is what the neighbouring guards already did for the tokens.
    """
    clean_id = sanitize_page_id(page_id)
    if "•" in (page_access_token or "") or "****" in (page_access_token or ""):
        page_access_token = ""
    if "•" in (gemini_api_key or "") or "****" in (gemini_api_key or ""):
        gemini_api_key = ""
    if "•" in (verify_token or "") or "****" in (verify_token or ""):
        verify_token = ""
    from core.field_crypto import encrypt_secret
    if clean_id.startswith("org_"):
        # Only bind_facebook may replace a self-service credential. Preserve it on catalog edits.
        page_access_token = ""
    elif page_access_token:
        page_access_token = encrypt_secret(page_access_token)
    if gemini_api_key:
        gemini_api_key = encrypt_secret(gemini_api_key)
    conn = get_connection()
    cursor = conn.cursor()
    magic = secrets.token_urlsafe(24)
    try:
        cursor.execute("""
            INSERT INTO pages (
                page_id, name, category, page_access_token, verify_token, is_active, 
                knowledge_json, gemini_api_key, monthly_token_limit, client_magic_token
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(page_id) DO UPDATE SET
                name = excluded.name,
                category = excluded.category,
                page_access_token = COALESCE(NULLIF(excluded.page_access_token, ''), pages.page_access_token),
                verify_token = COALESCE(NULLIF(excluded.verify_token, ''), pages.verify_token),
                is_active = excluded.is_active,
                knowledge_json = excluded.knowledge_json,
                gemini_api_key = COALESCE(NULLIF(excluded.gemini_api_key, ''), pages.gemini_api_key),
                monthly_token_limit = COALESCE(excluded.monthly_token_limit, pages.monthly_token_limit)
        """, (clean_id, name, category, page_access_token, verify_token, is_active, knowledge_json, gemini_api_key, monthly_token_limit, magic))
        conn.commit()
    except Exception:
        # E-02 Phase 10 (R16). Since revision `0006` a rejected `page_id` can be
        # refused by the namespace trigger. SQLite leaves the write transaction OPEN
        # when a statement is aborted, so this connection would be closed while still
        # holding it.
        #
        # MEASURED, not assumed: `close()` below releases that lock anyway, so with or
        # without this rollback the next writer succeeds (verified both ways against the
        # committed code). This is therefore defensive hygiene, not a bug fix, and it is
        # labelled as such. Relying on an implicit rollback inside `close()` to release a
        # lock is a fragile property of the driver, and the explicit rollback costs
        # nothing.
        #
        # The `database is locked` seen while developing this change was a *harness*
        # defect: a script left its own connection open, and that blocks every later
        # writer on SQLite whether or not this rollback exists. It was reproduced both
        # ways. Do not cite this block as the cure for it.
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        conn.close()
    return True

def delete_page(page_id: str) -> bool:
    """
    Delete a tenant and everything that belongs to it.

    The child rows are removed by the database, not by this function: every tenant-scoped
    table has ``page_id ... ON DELETE CASCADE`` (P1-06, revision `0003_foreign_keys`), so
    deleting the `pages` row is the whole operation. This used to walk a hand-maintained
    list of twelve table names, and that list had already drifted — it never deleted
    `comment_automations`, `tracked_links`, `audit_logs` or `task_jobs`, so deleting a
    tenant stranded those rows permanently.

    `audit_logs` is deliberately *not* deleted: its foreign key is `ON DELETE SET NULL`,
    so the audit trail outlives the tenant it describes.
    """
    if page_id == DEFAULT_PAGE_ID:
        return False  # Үндсэн хуудсыг устгахгүй
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM pages WHERE page_id = ?", (page_id,))
        deleted = cursor.rowcount > 0
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    # Phase 55 (F-54-4). This returned True for anything that was not DEFAULT_PAGE_ID, so
    # deleting a page that never existed reported a deletion - and `DELETE /api/pages/{id}`
    # then wrote a `page.delete` audit row naming a page that had never existed. Measured
    # live: `DELETE /api/pages/p55_never_a -> 200 {"status":"deleted"}`. The two reasons for
    # False are told apart by the caller: the default page is refused, a missing page is
    # reported as missing.
    return deleted

# ----------------- LEADS CRUD -----------------
def save_registration(
    name: str,
    phone: str,
    service: str = "",
    channel: str = "web",
    sender_id: str = "",
    notes: str = "",
    status: str = "шинэ",
    page_id: str = DEFAULT_PAGE_ID
) -> int:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO registrations (page_id, name, phone, service, channel, sender_id, status, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (page_id, name, phone, service, channel, sender_id, status, notes))
        reg_id = cursor.lastrowid

        if sender_id:
            display_name = name if name and name != "Баримт баталгаажсан" else None
            # E-01: tenant-scoped. The old `page_id = COALESCE(?, page_id)` always took the
            # NEW page_id, which reassigned the row to the most recent tenant.
            cursor.execute("""
                INSERT INTO session_states (sender_id, page_id, channel, customer_name, customer_phone, updated_at)
                VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(page_id, sender_id) DO UPDATE SET
                    customer_name = COALESCE(?, session_states.customer_name, ?),
                    customer_phone = COALESCE(?, session_states.customer_phone),
                    updated_at = CURRENT_TIMESTAMP
            """, (sender_id, page_id, channel, display_name or name, phone, display_name, name, phone))

        conn.commit()
    except Exception:
        # Phase 20: a rejected write must not strand the connection. This function used to
        # reach `conn.close()` only on the happy path, so a foreign-key violation left the
        # connection checked out of the pool and `idle in transaction`, holding its locks
        # for the life of the process. That is what made `restore_backup`'s atomic rollback
        # time out: a seeded registration failed, the leaked transaction kept ACCESS
        # EXCLUSIVE off `pages`, and the rollback reported ROLLBACK_FAILED instead of
        # restoring the pre-restore snapshot.
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        try:
            conn.close()
        except Exception:
            pass
    sync_to_csv()
    return reg_id

def update_lead_status(lead_id: int, status: str, notes: Optional[str] = None):
    conn = get_connection()
    try:
        cursor = conn.cursor()
        if notes is not None:
            cursor.execute("UPDATE registrations SET status = ?, notes = ? WHERE id = ?", (status, notes, lead_id))
        else:
            cursor.execute("UPDATE registrations SET status = ? WHERE id = ?", (status, lead_id))
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    sync_to_csv()

def get_all_registrations(page_id: Optional[str] = None) -> List[Dict]:
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        if page_id:
            cursor.execute("SELECT * FROM registrations WHERE page_id = ? ORDER BY created_at DESC", (page_id,))
        else:
            cursor.execute("SELECT * FROM registrations ORDER BY created_at DESC")
        rows = cursor.fetchall()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return [dict(row) for row in rows]

def sync_to_csv(page_id: Optional[str] = None) -> str:
    """Бүртгэлүүдийг CSV файл болон текст болгон экспортлох (Google Sheets & Excel UTF-8-BOM дэмжлэгтэй)"""
    rows = get_all_registrations(page_id=page_id)
    pages_map = {p["page_id"]: p["name"] for p in get_all_pages(mask_secrets=False)}
    
    output = io.StringIO()
    writer = csv.writer(output)
    # Толгой мөр (Cyrillic Mongolian - Excel болон Google Sheets дээр шууд гоё уншигдана)
    writer.writerow(["Бүртгэлийн №", "Огноо", "Хуудас / Салбар", "Харилцагчийн Нэр", "Утасны Дугаар", "Үйлчилгээ / Бүтээгдэхүүн", "Чатны Суваг", "Төлөв", "Тэмдэглэл"])
    
    for r in rows:
        p_name = pages_map.get(r.get("page_id", ""), r.get("page_id", ""))
        raw_notes = (r.get("notes") or "").strip()
        # Олон мөр бүхий урт текстийг нэг мөр болгон цэвэрлэж хүснэгт эвдрэхээс 100% сэргийлэх
        clean_notes = " | ".join([line.strip() for line in raw_notes.splitlines() if line.strip()])

        writer.writerow([
            r.get("id", ""),
            r.get("created_at", ""),
            p_name,
            r.get("name", ""),
            str(r.get("phone", "")),
            r.get("service", ""),
            r.get("channel", "web"),
            r.get("status", "шинэ"),
            clean_notes
        ])
    
    csv_content = output.getvalue()
    
    # Файлд хадгалах
    try:
        with open(CSV_PATH, mode="w", newline="", encoding="utf-8-sig") as f:
            f.write(csv_content)
    except Exception as e:
        logger.error(f"CSV sync error: {e}")
        
    return csv_content

def generate_excel(page_id: Optional[str] = None) -> io.BytesIO:
    """Бүртгэлүүдийг өндөр дизайнтай, жинхэнэ Microsoft Excel (.xlsx) файл болгон бэлтгэх"""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        from openpyxl.utils import get_column_letter

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Бүртгэлүүд"
        ws.views.sheetView[0].showGridLines = True

        # Толгой мөр
        headers = [
            "Бүртгэлийн №",
            "Огноо, цаг",
            "Хуудас / Салбар",
            "Харилцагчийн Нэр",
            "Утасны Дугаар",
            "Үйлчилгээ / Бүтээгдэхүүн",
            "Чатны Суваг",
            "Төлөв",
            "Тэмдэглэл / Баримтын Мэдээлэл"
        ]
        ws.append(headers)

        header_font = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
        header_align = Alignment(horizontal="center", vertical="center")
        thin_border = Border(
            left=Side(style="thin", color="CBD5E1"),
            right=Side(style="thin", color="CBD5E1"),
            top=Side(style="thin", color="CBD5E1"),
            bottom=Side(style="thin", color="CBD5E1")
        )

        ws.row_dimensions[1].height = 28
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_align
            cell.border = thin_border

        rows = get_all_registrations(page_id=page_id)
        pages_map = {p["page_id"]: p["name"] for p in get_all_pages(mask_secrets=False)}

        data_font = Font(name="Segoe UI", size=10, color="0F172A")
        alt_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
        center_align = Alignment(horizontal="center", vertical="center")
        left_align = Alignment(horizontal="left", vertical="center")

        for idx, r in enumerate(rows, start=2):
            ws.row_dimensions[idx].height = 22
            p_name = pages_map.get(r.get("page_id", ""), r.get("page_id", ""))
            
            raw_notes = (r.get("notes") or "").strip()
            clean_notes = " | ".join([line.strip() for line in raw_notes.splitlines() if line.strip()])

            phone_val = str(r.get("phone") or "")

            row_values = [
                r.get("id", ""),
                r.get("created_at", ""),
                p_name,
                r.get("name", ""),
                phone_val,
                r.get("service", ""),
                r.get("channel", "web"),
                r.get("status", "шинэ"),
                clean_notes
            ]
            ws.append(row_values)

            is_even = (idx % 2 == 0)
            for col_idx in range(1, len(row_values) + 1):
                cell = ws.cell(row=idx, column=col_idx)
                cell.font = data_font
                cell.border = thin_border
                if is_even:
                    cell.fill = alt_fill

                if col_idx in (1, 2, 7, 8):
                    cell.alignment = center_align
                else:
                    cell.alignment = left_align

                # Утасны дугаарыг text форматтай болгох (Scientific notation 5.96E+15 болон 0 хасагдахаас сэргийлэх)
                if col_idx == 5:
                    cell.number_format = "@"

        # Баганын өргөнийг автоматаар тохируулах
        for col in ws.columns:
            max_len = 0
            col_letter = get_column_letter(col[0].column)
            for cell in col:
                val_str = str(cell.value or "")
                if len(val_str) > max_len:
                    max_len = len(val_str)
            ws.column_dimensions[col_letter].width = max(12, min(max_len + 4, 60))

        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        return output
    except Exception as e:
        logger.error(f"Excel generation error: {e}")
        # Fallback to CSV as bytes
        csv_str = sync_to_csv(page_id=page_id)
        return io.BytesIO(csv_str.encode("utf-8-sig"))

# ----------------- MESSAGES & SESSIONS -----------------
def log_message(sender_id: str, channel: str, sender_type: str, content: str, page_id: str = DEFAULT_PAGE_ID):
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO messages (page_id, sender_id, channel, sender_type, content)
            VALUES (?, ?, ?, ?, ?)
        """, (page_id, sender_id, channel, sender_type, content))
        
        # E-01: the session identity is (page_id, sender_id). Conflict target and update are
        # both tenant-scoped, so one tenant's traffic can never move or overwrite another's row.
        cursor.execute("""
            INSERT INTO session_states (sender_id, page_id, channel, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(page_id, sender_id) DO UPDATE SET
                updated_at = CURRENT_TIMESTAMP
        """, (sender_id, page_id, channel))

        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()

def save_chat_message(page_id: str, sender_id: str, channel: str, sender_type: str, content: str):
    return log_message(sender_id=sender_id, channel=channel, sender_type=sender_type, content=content, page_id=page_id)

def get_conversation_history(sender_id: str, limit: int = 50, page_id: Optional[str] = None) -> List[Dict]:
    """
    Conversation history for one customer.

    E-01: `page_id` is required in practice — without it this returns every tenant's
    messages for that sender. It stays keyword-optional only so old call sites fail loudly
    (they are audited) rather than silently; all in-repo callers pass it.
    """
    if not page_id:
        raise ValueError("get_conversation_history requires page_id (tenant scope, E-01)")
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM messages
            WHERE sender_id = ? AND page_id = ?
            ORDER BY id DESC
            LIMIT ?
        """, (sender_id, str(page_id), limit))
        rows = cursor.fetchall()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return [dict(row) for row in reversed(rows)]

def get_active_sessions(page_id: Optional[str] = None) -> List[Dict]:
    """
    Active sessions, tenant-scoped.

    E-01: the correlated subqueries used to filter on `sender_id` alone, so each row's
    `last_message`, `last_sender_type` and `message_count` were computed across EVERY
    tenant that had ever seen that sender — a count and content leak even when the outer
    query was scoped. Every subquery now repeats `page_id`.
    """
    if not page_id:
        raise ValueError("get_active_sessions requires page_id (tenant scope, E-01)")
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT s.sender_id, s.page_id, s.channel, s.is_human_takeover, s.customer_name, s.customer_phone, s.updated_at,
                   (SELECT content FROM messages WHERE sender_id = s.sender_id AND page_id = s.page_id ORDER BY id DESC LIMIT 1) as last_message,
                   (SELECT sender_type FROM messages WHERE sender_id = s.sender_id AND page_id = s.page_id ORDER BY id DESC LIMIT 1) as last_sender_type,
                   (SELECT COUNT(*) FROM messages WHERE sender_id = s.sender_id AND page_id = s.page_id) as message_count
            FROM session_states s
            WHERE s.page_id = ? AND COALESCE(s.channel,'') <> 'preview'
            ORDER BY s.updated_at DESC
        """, (str(page_id),))
        rows = cursor.fetchall()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return [dict(row) for row in rows]

def session_belongs_to_page(sender_id: str, page_id: Optional[str] = None) -> bool:
    """
    True when THIS tenant has a session row for that sender.

    E-01: the positive tenancy check for takeover/send. Deliberately a row-existence test
    rather than "does any tenant know this sender" — the latter is the leak we removed.
    """
    if not page_id:
        raise ValueError("session_belongs_to_page requires page_id (tenant scope, E-01)")
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT 1 FROM session_states WHERE sender_id = ? AND page_id = ? LIMIT 1",
            (str(sender_id), str(page_id)),
        )
        row = cursor.fetchone()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return bool(row)


def set_human_takeover(sender_id: str, is_takeover: bool, page_id: Optional[str] = None):
    """E-01: takeover state belongs to one tenant's session, never to the sender globally."""
    if not page_id:
        raise ValueError("set_human_takeover requires page_id (tenant scope, E-01)")
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE session_states
            SET is_human_takeover = ?
            WHERE sender_id = ? AND page_id = ?
        """, (1 if is_takeover else 0, str(sender_id), str(page_id)))
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()

def is_session_human_takeover(sender_id: str, page_id: Optional[str] = None) -> bool:
    """E-01: another tenant's takeover must not silence this tenant's bot."""
    if not page_id:
        raise ValueError("is_session_human_takeover requires page_id (tenant scope, E-01)")
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT is_human_takeover FROM session_states WHERE sender_id = ? AND page_id = ?",
            (str(sender_id), str(page_id)),
        )
        row = cursor.fetchone()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return bool(row and row[0] == 1)

# ==================== 3-TIER CONVERSATION MEMORY (MEM0 & ZEP MODEL) ====================

def get_user_memory(page_id: str, user_id: str) -> Optional[Dict[str, Any]]:
    """Хэрэглэгчийн санах ойг татаж авах (Нэр, утас, сонирхол, өмнөх хүсэлт)"""
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT page_id, user_id, customer_name, phone, interests, notes, last_topic, updated_at
            FROM user_memories
            WHERE page_id = ? AND user_id = ?
        """, (str(page_id), str(user_id)))
        row = cursor.fetchone()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return dict(row) if row else None

def upsert_user_memory(
    page_id: str,
    user_id: str,
    customer_name: Optional[str] = None,
    phone: Optional[str] = None,
    interests: Optional[str] = None,
    notes: Optional[str] = None,
    last_topic: Optional[str] = None
):
    """Хэрэглэгчийн санах ойг үүсгэх эсвэл шинэчлэх (Idempotent update)"""
    if not page_id or not user_id:
        return
    conn = get_connection()
    try:
        cursor = conn.cursor()
        
        # Өмнөх мэдээлэл байгаа эсэхийг шалгах
        cursor.execute("SELECT customer_name, phone, interests, notes, last_topic FROM user_memories WHERE page_id = ? AND user_id = ?", (str(page_id), str(user_id)))
        existing = cursor.fetchone()
        
        if existing:
            new_name = customer_name if customer_name else existing[0]
            new_phone = phone if phone else existing[1]
            
            # Сонирхол нэмэгдсэн бол залгах
            old_interests = existing[2] or ""
            if interests and interests not in old_interests:
                new_interests = f"{old_interests}, {interests}".strip(", ")
            else:
                new_interests = interests or old_interests
                
            new_notes = notes if notes else existing[3]
            new_topic = last_topic if last_topic else existing[4]
            
            cursor.execute("""
                UPDATE user_memories
                SET customer_name = ?, phone = ?, interests = ?, notes = ?, last_topic = ?, updated_at = CURRENT_TIMESTAMP
                WHERE page_id = ? AND user_id = ?
            """, (new_name, new_phone, new_interests, new_notes, new_topic, str(page_id), str(user_id)))
        else:
            cursor.execute("""
                INSERT INTO user_memories (page_id, user_id, customer_name, phone, interests, notes, last_topic)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (str(page_id), str(user_id), customer_name, phone, interests, notes, last_topic))
            
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()

# -------------------------------------------------------------
# 6. ФИНТЕК & ТӨЛБӨРИЙН УДИРДЛАГА (QPAY v2, DEEP LINKS, E-BARIMT)
# -------------------------------------------------------------
def create_invoice(
    page_id: str,
    amount: int,
    description: str = "Үйлчилгээний төлбөр",
    sender_id: Optional[str] = None,
    channel: str = "web",
    qr_text: str = "",
    qr_image_url: str = "",
    deep_links: Optional[List[Dict[str, Any]]] = None,
    invoice_id: Optional[str] = None,
    currency: str = "MNT",
    qpay_invoice_id: Optional[str] = None
) -> Dict[str, Any]:
    """Шинэ төлбөрийн нэхэмжлэх үүсгэх"""
    if not invoice_id:
        import uuid
        invoice_id = f"INV-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}"
    
    deep_links_json = json.dumps(deep_links or [], ensure_ascii=False)
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO invoices (
                invoice_id, page_id, sender_id, channel, amount, currency, description,
                status, qr_text, qr_image_url, deep_links_json, qpay_invoice_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, ?, ?, ?)
        """, (
            invoice_id, str(page_id), sender_id, channel, int(amount), str(currency or "MNT"), description,
            qr_text, qr_image_url, deep_links_json, qpay_invoice_id
        ))
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    return get_invoice(invoice_id) or {}

def get_invoice(invoice_id: str) -> Optional[Dict[str, Any]]:
    """Нэхэмжлэхийн мэдээлэл авах"""
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,))
        row = cursor.fetchone()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    if not row:
        return None
    d = dict(row)
    try:
        d["deep_links"] = json.loads(d.get("deep_links_json") or "[]")
    except Exception:
        d["deep_links"] = []
    return d

def mark_invoice_paid(
    invoice_id: str,
    ebarimt_lottery: str = "",
    ebarimt_qr: str = "",
    provider_payment_id: Optional[str] = None,
    callback_verified: int = 0,
    require_transition: bool = False
) -> Optional[Dict[str, Any]]:
    """Нэхэмжлэхийг төлөгдсөн төлөвт оруулах ба И-Баримт олгох"""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        paid_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor.execute("""
            UPDATE invoices
            SET status = 'PAID',
                paid_at = ?,
                ebarimt_lottery = ?,
                ebarimt_qr = ?,
                provider_payment_id = COALESCE(?, provider_payment_id),
                callback_verified = CASE WHEN ? > 0 THEN ? ELSE COALESCE(callback_verified, 0) END
            WHERE invoice_id = ? AND status = 'PENDING'
        """, (
            paid_at,
            ebarimt_lottery,
            ebarimt_qr,
            provider_payment_id,
            int(callback_verified),
            int(callback_verified),
            invoice_id,
        ))
        transitioned = cursor.rowcount == 1
        if transitioned and callback_verified and provider_payment_id:
            cursor.execute("""INSERT INTO notification_locks (idempotency_key, channel)
                              VALUES (?, 'qpay') ON CONFLICT (idempotency_key) DO NOTHING""",
                           ("qpay_provider:" + str(provider_payment_id),))
            if cursor.rowcount != 1:
                conn.rollback()
                return None
            cursor.execute("""UPDATE registrations SET status='verified'
                WHERE EXISTS (SELECT 1 FROM order_invoices o JOIN invoices i
                ON i.page_id=o.page_id AND i.invoice_id=o.invoice_id
                WHERE o.invoice_id=? AND o.lead_id=registrations.id
                AND o.page_id=registrations.page_id AND i.callback_verified=1)""", (invoice_id,))
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    if require_transition and not transitioned:
        return None
    return get_invoice(invoice_id)

def list_invoices(page_id: Optional[str] = None, limit: int = 50, status: Optional[str] = None) -> List[Dict[str, Any]]:
    """Нэхэмжлэхүүдийн жагсаалт авах"""
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        query = "SELECT * FROM invoices"
        params = []
        conditions = []
        if page_id:
            conditions.append("page_id = ?")
            params.append(str(page_id))
        if status:
            conditions.append("status = ?")
            params.append(status)
            
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
            
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    
    res = []
    for r in rows:
        d = dict(r)
        try:
            d["deep_links"] = json.loads(d.get("deep_links_json") or "[]")
        except Exception:
            d["deep_links"] = []
        res.append(d)
    return res

def day_range_bounds(date_str: Optional[str] = None) -> Tuple[str, str]:
    """
    Тухайн өдрийн [эхлэл, дараагийн өдрийн эхлэл) хязгаарыг буцаана.

    P1-03 (B-04): `col LIKE '2026-11-16%'` нь зөвхөн TEXT баганад ажиллана. Хүснэгтийн
    `created_at` нь жинхэнэ `TIMESTAMP` үед PostgreSQL
    `operator does not exist: timestamp without time zone ~~ unknown` алдаа шиддэг.
    Хязгаарын харьцуулалт нь TEXT (ISO-8601) болон TIMESTAMP хоёр дээр ижил ажиллана.
    """
    if date_str:
        try:
            start_dt = datetime.strptime(str(date_str)[:10], "%Y-%m-%d")
        except ValueError:
            start_dt = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        start_dt = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    end_dt = start_dt + timedelta(days=1)
    return (
        start_dt.strftime("%Y-%m-%d %H:%M:%S"),
        end_dt.strftime("%Y-%m-%d %H:%M:%S"),
    )


def get_fintech_summary(page_id: Optional[str] = None) -> Dict[str, Any]:
    """Финтек хяналтын самбарын тоон үзүүлэлтүүд (KPIs)"""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        
        where_clause = " WHERE page_id = ?" if page_id else ""
        params = (str(page_id),) if page_id else ()
        
        # Нийт төлөгдсөн дүн
        cursor.execute(f"SELECT COALESCE(SUM(amount), 0), COUNT(id) FROM invoices{where_clause} {'AND' if page_id else 'WHERE'} status = 'PAID' AND SUBSTR(COALESCE(provider_payment_id,''),1,10) NOT IN ('SIMULATED_', 'MOCK_QPAY_')", params)  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
        paid_sum, paid_count = cursor.fetchone()
        cursor.execute("""SELECT COUNT(*) FROM invoices WHERE status='PAID'
                          AND TRIM(COALESCE(ebarimt_qr,'')) <> ''
                          AND (? = '' OR page_id=?)""", (page_id or "", page_id or ""))
        issued_count = cursor.fetchone()[0]
        
        # Хүлээгдэж буй нэхэмжлэхүүд
        cursor.execute(f"SELECT COALESCE(SUM(amount), 0), COUNT(id) FROM invoices{where_clause} {'AND' if page_id else 'WHERE'} status = 'PENDING'", params)  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
        pending_sum, pending_count = cursor.fetchone()
        
        # Өнөөдрийн орлого (P1-03: LIKE биш, хязгаарын харьцуулалт)
        day_start, day_end = day_range_bounds()
        today_params = (
            (str(page_id), day_start, day_end) if page_id else (day_start, day_end)
        )
        today_where = (
            " WHERE page_id = ? AND status = 'PAID' AND SUBSTR(COALESCE(provider_payment_id,''),1,10) NOT IN ('SIMULATED_', 'MOCK_QPAY_') AND paid_at >= ? AND paid_at < ?"
            if page_id
            else " WHERE status = 'PAID' AND SUBSTR(COALESCE(provider_payment_id,''),1,10) NOT IN ('SIMULATED_', 'MOCK_QPAY_') AND paid_at >= ? AND paid_at < ?"
        )
        cursor.execute(f"SELECT COALESCE(SUM(amount), 0), COUNT(id) FROM invoices{today_where}", today_params)  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
        today_sum, today_count = cursor.fetchone()

        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return {
        "total_revenue": int(paid_sum or 0),
        "paid_count": int(paid_count or 0),
        "issued_count": int(issued_count),
        "pending_revenue": int(pending_sum or 0),
        "pending_count": int(pending_count or 0),
        "today_revenue": int(today_sum or 0),
        "today_count": int(today_count or 0)
    }

def update_page_qpay_settings(page_id: str, username: str, password: str, invoice_code: str, ebarimt_enabled: int = 1) -> bool:
    """Хуудасны QPay тохиргоог хадгалах (production/DB_FIELD_ENCRYPTION_KEY үед нууц үгийг шифрлэнэ)"""
    from core.field_crypto import encrypt_secret
    stored_pw = encrypt_secret(password.strip())
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE pages
            SET qpay_username = ?, qpay_password = ?, qpay_invoice_code = ?, ebarimt_enabled = ?
            WHERE page_id = ?
        """, (username.strip(), stored_pw, invoice_code.strip(), int(ebarimt_enabled), str(page_id)))
        success = cursor.rowcount > 0
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return success

# -------------------------------------------------------------
# 7. КАРГО ТЭЭВЭР БА АГУУЛАХЫН БҮРТГЭЛ (CARGO MANAGEMENT)
# -------------------------------------------------------------
def upsert_cargo_package(
    page_id: str,
    tracking_code: str,
    customer_name: Optional[str] = None,
    customer_phone: Optional[str] = None,
    weight_kg: float = 0.0,
    price_amount: int = 0,
    status: str = "REGISTERED",
    warehouse_location: str = "УБ Агуулах",
    notes: Optional[str] = None,
    sender_id: Optional[str] = None,
    channel: str = "web"
) -> Dict[str, Any]:
    """Карго ачааны бүртгэл үүсгэх эсвэл шинэчлэх (Idempotent Upsert)"""
    tracking_clean = tracking_code.strip().upper()
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO cargo_packages (
                page_id, tracking_code, customer_name, customer_phone,
                weight_kg, price_amount, status, warehouse_location, notes,
                sender_id, channel
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(page_id, tracking_code) DO UPDATE SET
                customer_name = COALESCE(excluded.customer_name, cargo_packages.customer_name),
                customer_phone = COALESCE(excluded.customer_phone, cargo_packages.customer_phone),
                weight_kg = CASE WHEN excluded.weight_kg > 0 THEN excluded.weight_kg ELSE cargo_packages.weight_kg END,
                price_amount = CASE WHEN excluded.price_amount > 0 THEN excluded.price_amount ELSE cargo_packages.price_amount END,
                warehouse_location = excluded.warehouse_location,
                notes = COALESCE(excluded.notes, cargo_packages.notes)
        """, (
            str(page_id), tracking_clean, customer_name, customer_phone,
            float(weight_kg or 0.0), int(price_amount or 0), status,
            warehouse_location, notes, sender_id, channel
        ))
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    return get_cargo_package(page_id, tracking_clean) or {}

def get_cargo_package(page_id: str, tracking_code: str) -> Optional[Dict[str, Any]]:
    """Нэг карго ачааг кодоор хайх"""
    tracking_clean = tracking_code.strip().upper()
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM cargo_packages WHERE page_id = ? AND tracking_code = ?", (str(page_id), tracking_clean))
        row = cursor.fetchone()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return dict(row) if row else None

def find_cargo_by_phone_or_code(page_id: str, query: str) -> List[Dict[str, Any]]:
    """Утасны дугаар эсвэл карго кодоор ачаа хайх"""
    q_clean = query.strip().upper()
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM cargo_packages
            WHERE page_id = ? AND (
                tracking_code LIKE ? OR
                customer_phone LIKE ? OR
                customer_name LIKE ?
            )
            ORDER BY id DESC LIMIT 10
        """, (str(page_id), f"%{q_clean}%", f"%{q_clean}%", f"%{q_clean}%"))
        rows = cursor.fetchall()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return [dict(r) for r in rows]

def scan_arrive_package(
    page_id: str,
    tracking_code: str,
    location: str = "УБ Агуулах",
    weight_kg: Optional[float] = None,
    price_amount: Optional[int] = None,
    invoice_id: Optional[str] = None
) -> Dict[str, Any]:
    """
    Агуулахын ажилтан баркод уншуулахад:
    1. Төлөвийг 'ARRIVED_UB' болгох
    2. Байршил болон ирсэн огноог бүртгэх
    """
    tracking_clean = tracking_code.strip().upper()
    arrived_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    conn = get_connection()
    try:
        cursor = conn.cursor()
        
        # Хэрэв өмнө нь бүртгэлгүй байсан ч баркод уншуулсан бол шууд шинээр үүсгэнэ
        cursor.execute("SELECT id FROM cargo_packages WHERE page_id = ? AND tracking_code = ?", (str(page_id), tracking_clean))
        existing = cursor.fetchone()
        if not existing:
            cursor.execute("""
                INSERT INTO cargo_packages (
                    page_id, tracking_code, status, warehouse_location,
                    weight_kg, price_amount, arrived_at, invoice_id
                )
                VALUES (?, ?, 'ARRIVED_UB', ?, ?, ?, ?, ?)
            """, (
                str(page_id), tracking_clean, location,
                float(weight_kg or 0.0), int(price_amount or 0), arrived_at, invoice_id
            ))
        else:
            cursor.execute("""
                UPDATE cargo_packages
                SET status = 'ARRIVED_UB',
                    warehouse_location = ?,
                    arrived_at = ?,
                    weight_kg = COALESCE(?, weight_kg),
                    price_amount = COALESCE(?, price_amount),
                    invoice_id = COALESCE(?, invoice_id)
                WHERE page_id = ? AND tracking_code = ?
            """, (
                location, arrived_at, weight_kg, price_amount, invoice_id,
                str(page_id), tracking_clean
            ))
            
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    return get_cargo_package(page_id, tracking_clean) or {}

def mark_cargo_delivered(page_id: str, tracking_code: str) -> Optional[Dict[str, Any]]:
    """Ачааг олгосон төлөвт оруулах"""
    tracking_clean = tracking_code.strip().upper()
    delivered_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE cargo_packages
            SET status = 'DELIVERED', delivered_at = ?
            WHERE page_id = ? AND tracking_code = ?
        """, (delivered_at, str(page_id), tracking_clean))
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    return get_cargo_package(page_id, tracking_clean)

def list_cargo_packages(page_id: str, status: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
    """Карго ачаануудын жагсаалт"""
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        query = "SELECT * FROM cargo_packages WHERE page_id = ?"
        params = [str(page_id)]
        if status:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return [dict(r) for r in rows]

def get_cargo_summary(page_id: str) -> Dict[str, Any]:
    """Карго хяналтын самбарын үзүүлэлтүүд"""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        
        # Нийт ачаа
        cursor.execute("SELECT COUNT(id) FROM cargo_packages WHERE page_id = ?", (str(page_id),))
        total_count = cursor.fetchone()[0] or 0
        
        # УБ-т ирсэн
        cursor.execute("SELECT COUNT(id) FROM cargo_packages WHERE page_id = ? AND status = 'ARRIVED_UB'", (str(page_id),))
        arrived_count = cursor.fetchone()[0] or 0
        
        # Олгогдсон
        cursor.execute("SELECT COUNT(id) FROM cargo_packages WHERE page_id = ? AND status = 'DELIVERED'", (str(page_id),))
        delivered_count = cursor.fetchone()[0] or 0
        
        # Төлбөр хүлээгдэж буй
        cursor.execute("SELECT COUNT(id), COALESCE(SUM(price_amount), 0) FROM cargo_packages WHERE page_id = ? AND status = 'ARRIVED_UB' AND price_amount > 0", (str(page_id),))
        pending_pay_count, pending_pay_sum = cursor.fetchone()

        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return {
        "total_packages": int(total_count),
        "arrived_packages": int(arrived_count),
        "delivered_packages": int(delivered_count),
        "pending_payment_count": int(pending_pay_count or 0),
        "pending_payment_amount": int(pending_pay_sum or 0)
    }

# -------------------------------------------------------------
# 8. ӨГЛӨӨНИЙ ЭЗНИЙ ТАЙЛАН & TELEGRAM ТОХИРГОО
# -------------------------------------------------------------
def update_page_telegram_settings(
    page_id: str,
    bot_token: str,
    manager_chat_id: str,
    report_time: str = "08:30",
    report_enabled: int = 1
) -> bool:
    """Хуудасны Telegram эзний тохиргоог хадгалах (production/DB_FIELD_ENCRYPTION_KEY үед токеныг шифрлэнэ)"""
    from core.field_crypto import encrypt_secret
    stored_tok = encrypt_secret(bot_token.strip())
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE pages
            SET telegram_bot_token = ?, telegram_manager_chat_id = ?,
                daily_report_time = ?, daily_report_enabled = ?
            WHERE page_id = ?
        """, (stored_tok, manager_chat_id.strip(), report_time.strip(), int(report_enabled), str(page_id)))
        success = cursor.rowcount > 0
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return success

def get_daily_executive_metrics(page_id: Optional[str] = None, date_str: Optional[str] = None) -> Dict[str, Any]:
    """Өчигдрийн эсвэл өнөөдрийн гүйцэтгэлийн нэгдсэн тайлангийн тоонууд"""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        
        if not date_str:
            date_str = datetime.now().strftime("%Y-%m-%d")

        # P1-03 (B-04): range predicates work on both TEXT (ISO-8601) and TIMESTAMP columns.
        day_start, day_end = day_range_bounds(date_str)
        p_cond = " AND page_id = ?" if page_id else ""
        p_params = [day_start, day_end, str(page_id)] if page_id else [day_start, day_end]

        # 1. Шинэ харилцагч / Leads
        cursor.execute(
            f"SELECT COUNT(id) FROM registrations WHERE created_at >= ? AND created_at < ?{p_cond}",  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
            tuple(p_params),
        )
        leads_count = cursor.fetchone()[0] or 0

        # 2. Чат харилцан ярианууд
        cursor.execute(
            f"SELECT COUNT(DISTINCT sender_id) FROM messages WHERE COALESCE(channel,'') <> 'preview' AND created_at >= ? AND created_at < ?{p_cond}",  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
            tuple(p_params),
        )
        chats_count = cursor.fetchone()[0] or 0

        # 3. Карго ачаанууд (ирсэн)
        cursor.execute(
            f"SELECT COUNT(id) FROM cargo_packages WHERE arrived_at >= ? AND arrived_at < ?{p_cond}",  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
            tuple(p_params),
        )
        cargo_arrived = cursor.fetchone()[0] or 0

        # 4. QPay төлбөрүүд
        cursor.execute(
            f"SELECT COUNT(id), COALESCE(SUM(amount), 0) FROM invoices "  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
            f"WHERE status = 'PAID' AND SUBSTR(COALESCE(provider_payment_id,''),1,10) NOT IN ('SIMULATED_', 'MOCK_QPAY_') AND paid_at >= ? AND paid_at < ?{p_cond}",
            tuple(p_params),
        )
        paid_count, paid_amount = cursor.fetchone()
        
        # 5. Хүлээгдэж буй карго ачаа (төлөгдөөгүй)
        pending_p_cond = " WHERE page_id = ?" if page_id else ""
        pending_params = (str(page_id),) if page_id else ()
        cursor.execute(f"SELECT COUNT(id), COALESCE(SUM(price_amount), 0) FROM cargo_packages{pending_p_cond} {'AND' if page_id else 'WHERE'} status = 'ARRIVED_UB' AND price_amount > 0", pending_params)  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
        pending_cargo_count, pending_cargo_amount = cursor.fetchone()
        
        # 6. Эскалаци / Хүнтэй ярих хүсэлт гаргасан
        cursor.execute("SELECT COUNT(sender_id) FROM session_states WHERE COALESCE(channel,'') <> 'preview' AND is_human_takeover = 1" + (" AND page_id = ?" if page_id else ""), ((str(page_id),) if page_id else ()))  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
        escalated_count = cursor.fetchone()[0] or 0
        
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return {
        "date": date_str,
        "leads_count": int(leads_count),
        "chats_count": int(chats_count),
        "cargo_arrived": int(cargo_arrived),
        "paid_count": int(paid_count or 0),
        "paid_amount": int(paid_amount or 0),
        "pending_cargo_count": int(pending_cargo_count or 0),
        "pending_cargo_amount": int(pending_cargo_amount or 0),
        "escalated_count": int(escalated_count or 0)
    }

# -------------------------------------------------------------
# 9. АВТОМАТ МАРКЕТИНГ & ХАРИЛЦАГЧИЙГ СЭРГЭЭХ САН (RETENTION & BROADCAST)
# -------------------------------------------------------------
def get_automated_rules(page_id: str) -> List[Dict[str, Any]]:
    """Хуудасны автомат сэргээлтийн дүрмүүд (байхгүй бол анхны утгуудыг үүсгэнэ)"""
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        default_rules = [
            (
                page_id,
                "abandoned_chat",
                2,
                "Сайн байна уу? Танд үйлчилгээ болон үнийн мэдээлэл сонгоход тусламж хэрэгтэй юу? Та манай чатаар хүссэн асуултаа лавлаарай 😊",
                1
            ),
            (
                page_id,
                "cargo_pickup",
                48,
                "Сайн байна уу? Таны ачаа агуулахад бэлэн ирсэн байгаа шүү. Та ирж авахдаа чатаар олголтын кодоо хэлээрэй 📦",
                1
            ),
            (
                page_id,
                "retention_followup",
                600,
                "Сайн байна уу? Манайхаар үйлчлүүлснээс хойш сар орчим болжээ. Танд давтан үйлчилгээ эсвэл шинэ урамшууллын мэдээлэл хэрэгтэй бол бидэнд мэдэгдээрэй ✨",
                1
            )
        ]

        for p, r_type, delay, msg, active in default_rules:
            cursor.execute("""
                INSERT OR IGNORE INTO automated_rules (page_id, rule_type, delay_hours, message_template, is_active)
                VALUES (?, ?, ?, ?, ?)
            """, (str(p), r_type, delay, msg, active))
        conn.commit()

        cursor.execute("SELECT * FROM automated_rules WHERE page_id = ? ORDER BY id ASC", (str(page_id),))
        rows = [dict(r) for r in cursor.fetchall()]
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return rows

def update_automated_rule(page_id: str, rule_type: str, delay_hours: int, message_template: str, is_active: bool) -> bool:
    """Сэргээх дүрмийг шинэчлэх"""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO automated_rules (page_id, rule_type, delay_hours, message_template, is_active)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(page_id, rule_type) DO UPDATE SET
                delay_hours = excluded.delay_hours,
                message_template = excluded.message_template,
                is_active = excluded.is_active
        """, (str(page_id), rule_type, int(delay_hours), message_template.strip(), 1 if is_active else 0))
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    return True

def record_sent_followup(page_id: str, rule_type: str, sender_id: str, channel: str = "web") -> bool:
    """Илгээсэн сэргээх зурвасыг бүртгэх (давхардахаас сэргийлэх)"""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT OR IGNORE INTO sent_followups (page_id, rule_type, sender_id, channel)
            VALUES (?, ?, ?, ?)
        """, (str(page_id), rule_type, str(sender_id), channel))
        conn.commit()
        success = cursor.rowcount > 0
    except Exception:
        success = False
    finally:
        conn.close()
    return success

def is_followup_sent(page_id: str, rule_type: str, sender_id: str) -> bool:
    """Өмнө нь энэ харилцагч руу энэ дүрмээр зурвас очсон эсэх"""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id FROM sent_followups
            WHERE page_id = ? AND rule_type = ? AND sender_id = ?
        """, (str(page_id), rule_type, str(sender_id)))
        row = cursor.fetchone()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return bool(row)

def get_abandoned_chat_candidates(page_id: str, delay_hours: int = 2) -> List[Dict[str, Any]]:
    """Хаягдсан чат илрүүлэгч"""
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        threshold_iso = (datetime.now() - timedelta(hours=delay_hours)).strftime("%Y-%m-%d %H:%M:%S")
        max_threshold_iso = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")

        # P1-07 (B-12): `GROUP BY m.sender_id` while selecting m.channel / m.content /
        # m.created_at is invalid SQL. SQLite silently returns an arbitrary row; PostgreSQL
        # raises `GroupingError: column "m.channel" must appear in the GROUP BY clause`.
        # Effect on production: abandoned-chat detection raised on every worker tick, so
        # `run_worker_tick` aborted before retention reminders were dispatched.
        #
        # Portable fix: pick the *latest* message per sender explicitly. `m2.id` breaks ties
        # deterministically, and the correlated aggregate works on SQLite, PostgreSQL and
        # MySQL (no window functions required).
        cursor.execute("""
            SELECT m.sender_id, m.channel, m.content, m.created_at
            FROM messages m
            WHERE m.page_id = ?
              AND m.sender_type = 'user'
              AND m.created_at <= ?
              AND m.created_at >= ?
              AND m.sender_id NOT IN (
                  SELECT DISTINCT sender_id FROM registrations WHERE page_id = ? AND sender_id IS NOT NULL
              )
              AND m.sender_id NOT IN (
                  SELECT sender_id FROM sent_followups WHERE page_id = ? AND rule_type = 'abandoned_chat'
              )
              AND NOT EXISTS (
                  SELECT 1 FROM messages m2
                  WHERE m2.page_id = m.page_id
                    AND m2.sender_id = m.sender_id
                    AND m2.sender_type = 'user'
                    AND (
                        m2.created_at > m.created_at
                        OR (m2.created_at = m.created_at AND m2.id > m.id)
                    )
              )
            ORDER BY m.created_at DESC
            LIMIT 50
        """, (str(page_id), threshold_iso, max_threshold_iso, str(page_id), str(page_id)))

        rows = [dict(r) for r in cursor.fetchall()]
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return rows

def get_cargo_pickup_candidates(page_id: str, delay_hours: int = 48) -> List[Dict[str, Any]]:
    """Ачаагаа аваагүй байгаа хэрэглэгчид (ARRIVED_UB төлөвтэй, delay_hours өнгөрсөн)"""
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        threshold_iso = (datetime.now() - timedelta(hours=delay_hours)).strftime("%Y-%m-%d %H:%M:%S")

        cursor.execute("""
            SELECT c.*
            FROM cargo_packages c
            WHERE c.page_id = ?
              AND c.status = 'ARRIVED_UB'
              AND c.arrived_at <= ?
              AND c.sender_id IS NOT NULL
              AND c.sender_id != ''
              AND c.sender_id NOT IN (
                  SELECT sender_id FROM sent_followups WHERE page_id = ? AND rule_type = 'cargo_pickup'
              )
            LIMIT 50
        """, (str(page_id), threshold_iso, str(page_id)))

        rows = [dict(r) for r in cursor.fetchall()]
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return rows

def get_retention_candidates(page_id: str, delay_days: int = 25) -> List[Dict[str, Any]]:
    """25+ хоногийн өмнө бүртгэл үүссэн харилцагчид (хумс будалт, давтан үйлчилгээ)"""
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        threshold_iso = (datetime.now() - timedelta(days=delay_days)).strftime("%Y-%m-%d %H:%M:%S")

        cursor.execute("""
            SELECT r.*
            FROM registrations r
            WHERE r.page_id = ?
              AND r.created_at <= ?
              AND r.sender_id IS NOT NULL
              AND r.sender_id != ''
              AND r.sender_id NOT IN (
                  SELECT sender_id FROM sent_followups WHERE page_id = ? AND rule_type = 'retention_followup'
              )
            LIMIT 50
        """, (str(page_id), threshold_iso, str(page_id)))

        rows = [dict(r) for r in cursor.fetchall()]
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return rows

def get_broadcast_audience(page_id: str, segment: str = "all") -> List[Dict[str, Any]]:
    """1-Click Broadcast илгээх зорилтот харилцагчид"""
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        if segment == "leads_only":
            cursor.execute("""
                SELECT DISTINCT sender_id, channel, name, phone
                FROM registrations
                WHERE page_id = ? AND sender_id IS NOT NULL AND sender_id != ''
            """, (str(page_id),))
        elif segment == "unregistered":
            cursor.execute("""
                SELECT DISTINCT sender_id, channel, '' as name, '' as phone
                FROM messages
                WHERE page_id = ? AND sender_type = 'user' AND sender_id NOT IN (
                    SELECT DISTINCT sender_id FROM registrations WHERE page_id = ? AND sender_id IS NOT NULL
                )
            """, (str(page_id), str(page_id)))
        else:  # all
            cursor.execute("""
                SELECT DISTINCT sender_id, channel, '' as name, '' as phone
                FROM messages
                WHERE page_id = ? AND sender_type = 'user'
            """, (str(page_id),))

        rows = [dict(r) for r in cursor.fetchall()]
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return rows

def create_marketing_campaign(
    page_id: str,
    title: str,
    message: str,
    target_segment: str = "all",
    channel: str = "all",
    sent_count: int = 0
) -> Dict[str, Any]:
    """1-Click Broadcast кампэйн үүсгэж хадгалах"""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO marketing_campaigns (page_id, title, message, target_segment, channel, status, sent_count)
            VALUES (?, ?, ?, ?, ?, 'COMPLETED', ?)
        """, (str(page_id), title.strip(), message.strip(), target_segment, channel, sent_count))
        c_id = cursor.lastrowid
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    return {
        "id": c_id,
        "page_id": page_id,
        "title": title,
        "sent_count": sent_count,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M")
    }

def list_marketing_campaigns(page_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    """Өмнөх маркетинг кампэйнуудын жагсаалт"""
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM marketing_campaigns
            WHERE page_id = ?
            ORDER BY id DESC LIMIT ?
        """, (str(page_id), limit))
        rows = [dict(r) for r in cursor.fetchall()]
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return rows

def get_marketing_summary(page_id: str) -> Dict[str, Any]:
    """Маркетингийн хураангуй тооцоолол"""
    conn = get_connection()
    try:
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(id) FROM marketing_campaigns WHERE page_id = ?", (str(page_id),))
        total_campaigns = cursor.fetchone()[0] or 0

        cursor.execute("SELECT COALESCE(SUM(sent_count), 0) FROM marketing_campaigns WHERE page_id = ?", (str(page_id),))
        total_broadcast_sent = cursor.fetchone()[0] or 0

        cursor.execute("SELECT COUNT(id) FROM sent_followups WHERE page_id = ?", (str(page_id),))
        total_followups_sent = cursor.fetchone()[0] or 0

        cursor.execute("SELECT COUNT(DISTINCT sender_id) FROM messages WHERE page_id = ? AND sender_type = 'user'", (str(page_id),))
        total_audience = cursor.fetchone()[0] or 0

        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return {
        "total_campaigns": int(total_campaigns),
        "total_broadcast_sent": int(total_broadcast_sent),
        "total_followups_sent": int(total_followups_sent),
        "total_audience": int(total_audience)
    }

# -------------------------------------------------------------
# 10. ЦАГ ЗАХИАЛГА & ХУАНЛИЙН САН (APPOINTMENTS & CALENDAR)
# -------------------------------------------------------------
def is_slot_available(page_id: str, appointment_date: str, appointment_time: str, service_name: Optional[str] = None) -> bool:
    """Тухайн өдөр болон цагт сул цаг байгаа эсэх"""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        query = "SELECT id FROM appointments WHERE page_id = ? AND appointment_date = ? AND appointment_time = ? AND status != 'CANCELLED'"
        params = [str(page_id), appointment_date.strip(), appointment_time.strip()]
        if service_name:
            query += " AND service_name = ?"
            params.append(service_name.strip())
        cursor.execute(query, tuple(params))
        row = cursor.fetchone()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return row is None

def create_appointment(
    page_id: str,
    customer_name: str,
    customer_phone: str,
    service_name: str,
    appointment_date: str,
    appointment_time: str,
    sender_id: Optional[str] = None,
    channel: str = "web",
    notes: str = ""
) -> Optional[Dict[str, Any]]:
    """Шинэ цаг захиалга үүсгэх (хэрэв сул бол)"""
    if not is_slot_available(page_id, appointment_date, appointment_time, service_name):
        return None
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO appointments (
                page_id, customer_name, customer_phone, service_name,
                appointment_date, appointment_time, sender_id, channel, notes, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'CONFIRMED')
        """, (
            str(page_id), customer_name.strip(), customer_phone.strip(), service_name.strip(),
            appointment_date.strip(), appointment_time.strip(), sender_id, channel, notes.strip()
        ))
        a_id = cursor.lastrowid
        conn.commit()
    except Exception as exc:
        if "unique" in str(exc).lower() or "constraint" in str(exc).lower():
            return None
        raise
    finally:
        conn.close()

    # Сэжимд давхар хадгалах
    save_registration(
        name=customer_name,
        phone=customer_phone,
        service=f"{service_name} ({appointment_date} {appointment_time})",
        channel=channel,
        page_id=page_id,
        sender_id=sender_id,
        notes=f"Цаг захиалга #{a_id}: {notes}"
    )

    return get_appointment(a_id)

def get_appointment(appointment_id: int) -> Optional[Dict[str, Any]]:
    """Цаг захиалгын мэдээлэл авах"""
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM appointments WHERE id = ?", (int(appointment_id),))
        row = cursor.fetchone()
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return dict(row) if row else None

def list_appointments(
    page_id: str,
    date_str: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 50
) -> List[Dict[str, Any]]:
    """Цаг захиалгуудын жагсаалт"""
    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        conditions = ["page_id = ?"]
        params = [str(page_id)]
        if date_str:
            conditions.append("appointment_date = ?")
            params.append(date_str)
        if status:
            conditions.append("status = ?")
            params.append(status)
        query = f"SELECT * FROM appointments WHERE {' AND '.join(conditions)} ORDER BY appointment_date ASC, appointment_time ASC LIMIT ?"  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
        params.append(limit)
        cursor.execute(query, tuple(params))
        rows = [dict(r) for r in cursor.fetchall()]
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return rows

def update_appointment_status(appointment_id: int, status: str) -> bool:
    """Цаг захиалгын төлөв өөрчлөх ('CONFIRMED', 'COMPLETED', 'CANCELLED')"""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("UPDATE appointments SET status = ? WHERE id = ?", (status, int(appointment_id)))
        success = cursor.rowcount > 0
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    return success

def get_pending_appointment_reminders(hours_ahead: int = 2) -> List[Dict[str, Any]]:
    """
    2 цагийн өмнө сануулах шаардлагатай цаг захиалгууд:
    (Өнөөдрийн огноо, цаг нь одоогоос <= 2 цагийн дараа эхлэх, reminder_sent = 0, status = 'CONFIRMED')
    """
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    current_time_str = now.strftime("%H:%M")
    two_hours_later_str = (now + timedelta(hours=hours_ahead)).strftime("%H:%M")

    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM appointments
            WHERE appointment_date = ?
              AND appointment_time >= ?
              AND appointment_time <= ?
              AND reminder_sent = 0
              AND status = 'CONFIRMED'
        """, (today_str, current_time_str, two_hours_later_str))
        rows = [dict(r) for r in cursor.fetchall()]
        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return rows

def mark_appointment_reminder_sent(appointment_id: int) -> bool:
    """Сануулга илгээгдсэнийг тэмдэглэх"""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("UPDATE appointments SET reminder_sent = 1 WHERE id = ?", (int(appointment_id),))
        success = cursor.rowcount > 0
        conn.commit()
        # Phase 55 (F-55-1): released in a `finally`. An exception between
        # `get_connection()` and `conn.close()` used to leak this connection holding its
        # write lock, so whichever request lost the race waited the full 5s busy_timeout
        # and then failed with `database is locked` (SQLite) or lost a pool slot
        # (PostgreSQL). Measured: an IntegrityError from a foreign key on `page_id`
        # made the very next `save_page` raise `OperationalError`.
    finally:
        conn.close()
    return success

def get_appointments_summary(page_id: str) -> Dict[str, Any]:
    """Цаг захиалгын самбарын хураангуй тооцоолол"""
    today_str = datetime.now().strftime("%Y-%m-%d")
    conn = get_connection()
    try:
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(id) FROM appointments WHERE page_id = ? AND appointment_date = ? AND status = 'CONFIRMED'", (str(page_id), today_str))
        today_confirmed = cursor.fetchone()[0] or 0

        cursor.execute("SELECT COUNT(id) FROM appointments WHERE page_id = ? AND status = 'CONFIRMED'", (str(page_id),))
        total_upcoming = cursor.fetchone()[0] or 0

        cursor.execute("SELECT COUNT(id) FROM appointments WHERE page_id = ? AND status = 'COMPLETED'", (str(page_id),))
        total_completed = cursor.fetchone()[0] or 0

        cursor.execute("SELECT COUNT(id) FROM appointments WHERE page_id = ?", (str(page_id),))
        total_all = cursor.fetchone()[0] or 0

        # Phase 55 (F-55-1): released in a `finally`. A reader that raised leaked its
        # connection too - a pool slot under PostgreSQL, an open read transaction that
        # blocks a WAL checkpoint under SQLite. See the note on `log_message`.
    finally:
        conn.close()
    return {
        "today_confirmed": int(today_confirmed),
        "total_upcoming": int(total_upcoming),
        "total_completed": int(total_completed),
        "total_all": int(total_all)
    }

# -------------------------------------------------------------
# 10. COMMENT-TO-DM AUTOMATIONS, TRACKED LINKS & ROI ANALYTICS
# -------------------------------------------------------------

def create_comment_automation(
    page_id: str,
    name: str,
    dm_message_text: str,
    post_id: str = "*",
    keyword_pattern: str = "*",
    public_reply_text: str = "Танд чат руу дэлгэрэнгүй мэдээлэл илгээлээ! ✅",
    cta_button_text: str = "",
    cta_url: str = "",
    is_active: int = 1,
) -> Dict[str, Any]:
    """Сэтгэгдлээс шууд DM рүү хариулах автоматжуулалт үүсгэх"""
    conn = None
    cursor = None
    try:
        conn = get_connection()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO comment_automations
                (page_id, name, post_id, keyword_pattern, public_reply_text, dm_message_text, cta_button_text, cta_url, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(page_id or DEFAULT_PAGE_ID),
                str(name).strip(),
                str(post_id or "*").strip() or "*",
                str(keyword_pattern or "*").strip() or "*",
                str(public_reply_text or "").strip(),
                str(dm_message_text).strip(),
                str(cta_button_text or "").strip(),
                str(cta_url or "").strip(),
                1 if is_active else 0,
            ),
        )
        new_id = cursor.lastrowid
        conn.commit()
        cursor.execute("SELECT * FROM comment_automations WHERE id = ?", (new_id,))
        row = cursor.fetchone()
        return dict(row) if row else {"id": new_id, "page_id": page_id, "name": name}
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def list_comment_automations(page_id: Optional[str] = None, active_only: bool = False) -> List[Dict[str, Any]]:
    """Тухайн салбарын Comment-to-DM автоматжуулалтын жагсаалт"""
    conn = None
    cursor = None
    try:
        conn = get_connection()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        conds = []
        params: List[Any] = []
        if page_id:
            conds.append("page_id = ?")
            params.append(str(page_id))
        if active_only:
            conds.append("is_active = 1")
        where_sql = (" WHERE " + " AND ".join(conds)) if conds else ""
        cursor.execute(f"SELECT * FROM comment_automations{where_sql} ORDER BY id DESC", tuple(params))  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
        return [dict(r) for r in cursor.fetchall()]
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def get_comment_automation(automation_id: int) -> Optional[Dict[str, Any]]:
    conn = None
    cursor = None
    try:
        conn = get_connection()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM comment_automations WHERE id = ?", (int(automation_id),))
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def toggle_comment_automation(automation_id: int, page_id: Optional[str] = None, is_active: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """Автоматжуулалтыг 1 товшилтоор ON/OFF болгох (Tenant-safe)"""
    conn = None
    cursor = None
    try:
        conn = get_connection()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        if page_id:
            cursor.execute("SELECT * FROM comment_automations WHERE id = ? AND page_id = ?", (int(automation_id), str(page_id)))
        else:
            cursor.execute("SELECT * FROM comment_automations WHERE id = ?", (int(automation_id),))
        row = cursor.fetchone()
        if not row:
            return None
        current = dict(row)
        new_state = (1 if is_active else 0) if is_active is not None else (0 if current.get("is_active") else 1)
        cursor.execute("UPDATE comment_automations SET is_active = ? WHERE id = ?", (new_state, int(automation_id)))
        conn.commit()
        current["is_active"] = new_state
        return current
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def delete_comment_automation(automation_id: int, page_id: Optional[str] = None) -> bool:
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        if page_id:
            cursor.execute("DELETE FROM comment_automations WHERE id = ? AND page_id = ?", (int(automation_id), str(page_id)))
        else:
            cursor.execute("DELETE FROM comment_automations WHERE id = ?", (int(automation_id),))
        deleted = (cursor.rowcount or 0) > 0
        conn.commit()
        return deleted
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def increment_comment_automation_trigger(automation_id: int) -> None:
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE comment_automations SET trigger_count = COALESCE(trigger_count, 0) + 1 WHERE id = ?",
            (int(automation_id),),
        )
        conn.commit()
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def create_tracked_link(
    page_id: str,
    target_url: str,
    title: str = "",
    automation_id: Optional[int] = None,
    code: Optional[str] = None,
) -> Dict[str, Any]:
    """CTR хяналттай богино холбоос (/r/{code}) үүсгэх"""
    short_code = (code or secrets.token_urlsafe(6)).replace("-", "").replace("_", "")[:10]
    conn = None
    cursor = None
    try:
        conn = get_connection()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO tracked_links (code, page_id, automation_id, title, target_url, clicks_count)
            VALUES (?, ?, ?, ?, ?, 0)
            """,
            (short_code, str(page_id or DEFAULT_PAGE_ID), automation_id, str(title or "").strip(), str(target_url).strip()),
        )
        new_id = cursor.lastrowid
        conn.commit()
        cursor.execute("SELECT * FROM tracked_links WHERE id = ?", (new_id,))
        row = cursor.fetchone()
        return dict(row) if row else {"id": new_id, "code": short_code, "target_url": target_url}
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def resolve_and_increment_tracked_link(code: str) -> Optional[Dict[str, Any]]:
    """Богино холбоосыг олж, дарсан тоог атомикаар +1 нэмэгдүүлэх"""
    conn = None
    cursor = None
    try:
        conn = get_connection()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM tracked_links WHERE code = ?", (str(code).strip(),))
        row = cursor.fetchone()
        if not row:
            return None
        link_data = dict(row)
        cursor.execute("UPDATE tracked_links SET clicks_count = COALESCE(clicks_count, 0) + 1 WHERE id = ?", (link_data["id"],))
        conn.commit()
        link_data["clicks_count"] = int(link_data.get("clicks_count") or 0) + 1
        return link_data
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def list_tracked_links(page_id: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = None
    cursor = None
    try:
        conn = get_connection()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        if page_id:
            cursor.execute("SELECT * FROM tracked_links WHERE page_id = ? ORDER BY id DESC", (str(page_id),))
        else:
            cursor.execute("SELECT * FROM tracked_links ORDER BY id DESC")
        return [dict(r) for r in cursor.fetchall()]
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def get_roi_analytics(page_id: Optional[str] = None, seconds_per_reply: float = 30.0, hourly_wage_mnt: int = 15000) -> Dict[str, Any]:
    """
    noflow-аас санаа авсан ROI & Хэмнэсэн Цагийн Аналитик:
    - Нийт харилцсан хүн (unique_contacts)
    - Ботын илгээсэн мессеж (bot_messages)
    - Хариулсан сэтгэгдэл (comment_replies)
    - Холбоос дарсан тоо (link_clicks)
    - Хэмнэсэн цаг ба төгрөгийн хэмнэлт (estimated_hours_saved, estimated_cost_saved_mnt)
    - Төлбөрийн хөрвүүлэлт (invoices_created, invoices_paid, paid_revenue_mnt)
    """
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        p_where = " WHERE page_id = ?" if page_id else ""
        p_params = (str(page_id),) if page_id else ()

        contact_where = " WHERE COALESCE(channel,'') <> 'preview'" + (" AND page_id = ?" if page_id else "")
        cursor.execute(f"SELECT COUNT(DISTINCT sender_id) FROM messages{contact_where}", p_params)  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
        unique_contacts = int(cursor.fetchone()[0] or 0)

        msg_bot_where = " WHERE page_id = ? AND sender_type = 'bot'" if page_id else " WHERE sender_type = 'bot'"
        msg_bot_where += " AND COALESCE(channel,'') <> 'preview' AND SUBSTR(sender_id,1,13) <> 'meta_comment_'"
        cursor.execute(f"SELECT COUNT(id) FROM messages{msg_bot_where}", p_params)  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
        bot_messages = int(cursor.fetchone()[0] or 0)

        cursor.execute(f"SELECT COALESCE(SUM(trigger_count), 0), COUNT(id) FROM comment_automations{p_where}", p_params)  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
        ca_row = cursor.fetchone()
        comment_replies = int(ca_row[0] or 0)
        automations_total = int(ca_row[1] or 0)

        active_where = " WHERE page_id = ? AND is_active = 1" if page_id else " WHERE is_active = 1"
        cursor.execute(f"SELECT COUNT(id) FROM comment_automations{active_where}", p_params)  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
        automations_active = int(cursor.fetchone()[0] or 0)

        cursor.execute(f"SELECT COALESCE(SUM(clicks_count), 0) FROM tracked_links{p_where}", p_params)  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
        link_clicks = int(cursor.fetchone()[0] or 0)

        invoice_where = " WHERE 1=1 AND SUBSTR(COALESCE(provider_payment_id,''),1,10) NOT IN ('SIMULATED_', 'MOCK_QPAY_')" + (" AND page_id = ?" if page_id else "")
        cursor.execute(f"SELECT COUNT(id) FROM invoices{invoice_where}", p_params)  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
        invoices_created = int(cursor.fetchone()[0] or 0)

        paid_where = " WHERE page_id = ? AND status = 'PAID'" if page_id else " WHERE status = 'PAID'"
        paid_where += " AND SUBSTR(COALESCE(provider_payment_id,''),1,10) NOT IN ('SIMULATED_', 'MOCK_QPAY_')"
        cursor.execute(f"SELECT COUNT(id), COALESCE(SUM(amount), 0) FROM invoices{paid_where}", p_params)  # nosec B608 - Phase 26: fragment is a literal-only conditional; every value is bound as a parameter
        paid_row = cursor.fetchone()
        invoices_paid = int(paid_row[0] or 0)
        paid_revenue_mnt = int(paid_row[1] or 0)

        total_interactions = bot_messages + comment_replies
        hours_saved = round((total_interactions * seconds_per_reply) / 3600.0, 1)
        cost_saved_mnt = int(round(hours_saved * hourly_wage_mnt))
        payment_conversion_pct = round((invoices_paid / invoices_created) * 100.0, 1) if invoices_created > 0 else 0.0

        return {
            "page_id": page_id,
            "unique_contacts": unique_contacts,
            "bot_messages": bot_messages,
            "comment_replies": comment_replies,
            "total_interactions": total_interactions,
            "link_clicks": link_clicks,
            "automations_total": automations_total,
            "automations_active": automations_active,
            "estimated_hours_saved": hours_saved,
            "estimated_cost_saved_mnt": cost_saved_mnt,
            "seconds_per_reply_assumption": seconds_per_reply,
            "invoices_created": invoices_created,
            "invoices_paid": invoices_paid,
            "paid_revenue_mnt": paid_revenue_mnt,
            "payment_conversion_pct": payment_conversion_pct,
        }
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


if __name__ == "__main__":
    init_db()
    print("Database & Multi-Tenant RBAC Auth initialized successfully!")

def linked_lead_id(page_id, invoice_id):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT lead_id FROM order_invoices WHERE page_id=? AND invoice_id=?", (page_id, invoice_id))
        row = cur.fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def reserve_order_invoice(page_id, lead_id, invoice_id):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""INSERT INTO order_invoices (lead_id, page_id, invoice_id)
            SELECT id, page_id, ? FROM registrations WHERE page_id=? AND id=?
            AND status IN ('new','шинэ','contacted') AND COALESCE(channel,'') <> 'preview'
            ON CONFLICT (lead_id) DO NOTHING""", (invoice_id, page_id, lead_id))
        claimed = cur.rowcount == 1
        conn.commit()
        return claimed
    finally:
        conn.close()


def order_funnel(page_id, days):
    from datetime import datetime, timedelta, timezone
    start = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""SELECT COUNT(DISTINCT sender_id) FROM messages
            WHERE page_id=? AND sender_type='user' AND created_at>=?
            AND COALESCE(channel,'') <> 'preview'""", (page_id, start))
        chats = cur.fetchone()[0]
        cur.execute("""SELECT COUNT(*), COUNT(i.invoice_id),
            SUM(CASE WHEN i.status='PAID' AND i.callback_verified=1 THEN 1 ELSE 0 END),
            SUM(CASE WHEN i.status='PAID' AND i.callback_verified=1 THEN i.amount ELSE 0 END),
            SUM(CASE WHEN i.status='REFUNDED' THEN 1 ELSE 0 END),
            SUM(CASE WHEN i.status='PENDING' THEN 1 ELSE 0 END)
            FROM registrations r LEFT JOIN order_invoices o ON o.lead_id=r.id AND o.page_id=r.page_id
            LEFT JOIN invoices i ON i.invoice_id=o.invoice_id AND i.page_id=o.page_id
            WHERE r.page_id=? AND r.created_at>=? AND COALESCE(r.channel,'') <> 'preview'
            AND SUBSTR(COALESCE(r.service,''),1,5) <> 'QPay:'""", (page_id, start))
        keys = ('leads','invoiced','paid','revenue','refunded','pending')
        return dict(zip(keys, (int(v or 0) for v in cur.fetchone())), chats=chats)
    finally:
        conn.close()
