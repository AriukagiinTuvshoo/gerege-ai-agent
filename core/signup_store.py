"""Server-held OAuth tickets and tenant ownership. Never derive identity from form data."""
import hashlib
import json
import os
import re
import secrets
import time
import uuid
from contextlib import contextmanager
from urllib.parse import urlsplit

from fastapi import HTTPException
import database
from core.field_crypto import encrypt_secret, decrypt_secret


@contextmanager
def transaction():
    conn = database.get_connection()
    try:
        yield conn.cursor()
        conn.commit()
    finally:
        conn.close()


def base_url():
    return os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")


def enabled():
    url = urlsplit(base_url())
    return bool(os.getenv("SELF_SERVICE_ENABLED") == "1" and url.scheme == "https"
                and url.hostname and not (url.username or url.password or url.path or url.query or url.fragment)
                and len(os.getenv("DB_FIELD_ENCRYPTION_KEY", "").strip()) >= 32
                and not database._is_vercel_ephemeral_sqlite())


def check_origin(request):
    if not enabled() or request.headers.get("origin") != base_url():
        raise HTTPException(403, "Хүсэлтийн эх үүсвэр зөвшөөрөгдөөгүй.")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def put_ticket(kind, data, ttl, *, token=None):
    token = token or secrets.token_urlsafe(32)
    now = int(time.time())
    with transaction() as cur:
        cur.execute("DELETE FROM signup_tickets WHERE expires <= ?", (now,))
        cur.execute("INSERT INTO signup_tickets (digest,payload,expires) VALUES (?,?,?)",
                    (digest(kind + ":" + token), encrypt_secret(json.dumps(data), force=True), now + ttl))
    return token


def ticket_data(kind, ticket, consume=False):
    if not ticket or len(ticket) > 512:
        return None
    key = digest(kind + ":" + ticket)
    with transaction() as cur:
        cur.execute("SELECT payload FROM signup_tickets WHERE digest=? AND expires>?", (key, int(time.time())))
        row = cur.fetchone()
        if not row:
            return None
        if consume:
            cur.execute("DELETE FROM signup_tickets WHERE digest=?", (key,))
            if cur.rowcount != 1:
                return None
        value = decrypt_secret(row[0])
        return json.loads(value) if value else None


def take_ticket(kind, ticket):
    return ticket_data(kind, ticket, True)


def require_owner(request):
    if request.method != "GET":
        check_origin(request)
    token = request.cookies.get("session_token")
    session = database.get_session(token) if token and enabled() else None
    owner = ticket_data("owner", token) if session else None
    if not owner or session["role"] != "client" or owner["page_id"] != session["page_id"]:
        raise HTTPException(401, "Google бүртгэлээрээ дахин нэвтэрнэ үү.")
    page = database.get_page(owner["page_id"], mask_secrets=True)
    if not page or not page.get("is_active"):
        raise HTTPException(403, "Байгууллага идэвхгүй байна.")
    return owner["page_id"]


def workspace_for(subject):
    with transaction() as cur:
        cur.execute("SELECT page_id FROM signup_workspaces WHERE google_subject=?", (digest(subject),))
        row = cur.fetchone()
        return row[0] if row else None


def create_workspace(subject, name, industry):
    pid = "org_" + uuid.uuid4().hex
    knowledge = json.dumps({"company": {"name": name}, "services": [], "faqs": []}, ensure_ascii=False)
    try:
        with transaction() as cur:
            cur.execute("""INSERT INTO pages
                (page_id,name,category,knowledge_json,is_active,ai_provider,monthly_token_limit,tokens_used,
                 daily_report_enabled,ebarimt_enabled,page_access_token,verify_token)
                VALUES (?,?,?,?,1,'gemini',100000,0,0,0,'','')""", (pid, name, industry, knowledge))
            cur.execute("INSERT INTO signup_workspaces (page_id,google_subject) VALUES (?,?)", (pid, digest(subject)))
    except Exception:
        existing = workspace_for(subject)
        if existing:
            return existing
        raise
    return pid


def status(pid):
    with transaction() as cur:
        cur.execute("""SELECT p.name,w.facebook_id,w.active FROM signup_workspaces w
                       JOIN pages p ON p.page_id=w.page_id WHERE w.page_id=?""", (pid,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(403, "Байгууллага олдсонгүй.")
        return dict(workspace_id=pid, workspace_name=row[0], facebook_id=row[1], active=bool(row[2]))


def set_active(pid, active):
    with transaction() as cur:
        cur.execute("UPDATE signup_workspaces SET active=? WHERE page_id=? AND facebook_id IS NOT NULL",
                    (int(active), pid))
        if cur.rowcount != 1:
            raise HTTPException(409, "Эхлээд Facebook хуудсаа холбоно уу.")


def _check_available(cur, workspace_id, facebook_id):
    if not re.fullmatch(r"[1-9][0-9]{0,31}", facebook_id) or facebook_id in (
            str(database.DEFAULT_PAGE_ID), os.getenv("META_PAGE_ID", "").strip()):
        raise ValueError("reserved")
    cur.execute("SELECT 1 FROM pages WHERE page_id=?", (facebook_id,))
    if cur.fetchone():
        raise ValueError("reserved")
    cur.execute("SELECT 1 FROM signup_workspaces WHERE facebook_id=? AND page_id<>?", (facebook_id, workspace_id))
    if cur.fetchone():
        raise ValueError("reserved")
    cur.execute("SELECT facebook_id FROM signup_workspaces WHERE page_id=?", (workspace_id,))
    row = cur.fetchone()
    if not row or row[0] not in (None, facebook_id):
        raise ValueError("unavailable")


def assert_facebook_available(workspace_id, facebook_id):
    with transaction() as cur:
        _check_available(cur, workspace_id, facebook_id)


def bind_facebook(workspace_id, facebook_id, page_token):
    if not page_token.strip() or page_token.startswith("enc:"):
        raise ValueError("invalid")
    try:
        with transaction() as cur:
            _check_available(cur, workspace_id, facebook_id)
            cur.execute("""UPDATE signup_workspaces SET facebook_id=?,active=0
                           WHERE page_id=? AND (facebook_id IS NULL OR facebook_id=?)""",
                        (facebook_id, workspace_id, facebook_id))
            if cur.rowcount != 1:
                raise ValueError("unavailable")
            cur.execute("UPDATE pages SET page_access_token=? WHERE page_id=? AND is_active=1",
                        (encrypt_secret(page_token, force=True), workspace_id))
            if cur.rowcount != 1:
                raise ValueError("inactive")
    except Exception as exc:
        if type(exc).__name__ in ("IntegrityError", "UniqueViolation"):
            raise ValueError("reserved") from None
        raise


def _mapping(value, inbound):
    column = "facebook_id" if inbound else "page_id"
    with transaction() as cur:
        cur.execute(f"""SELECT w.page_id,w.facebook_id,w.active,p.is_active FROM signup_workspaces w
                        JOIN pages p ON p.page_id=w.page_id WHERE w.{column}=?""", (value,))
        return cur.fetchone()


def is_reserved(facebook_id):
    return bool(_mapping(facebook_id, True))


def resolve_inbound(facebook_id):
    if str(facebook_id).startswith("org_"):
        return None
    row = _mapping(facebook_id, True)
    if not row:
        return facebook_id
    return row[0] if enabled() and row[2] and row[3] else None


def resolve_outbound(workspace_id):
    if not str(workspace_id).startswith("org_"):
        return None if is_reserved(workspace_id) else workspace_id
    row = _mapping(workspace_id, False)
    return row[1] if row and enabled() and row[2] and row[3] else None
