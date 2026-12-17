"""Self-service sign-in via Google OIDC authorization code + PKCE."""
import base64
import hashlib
import os
from pathlib import Path
import secrets
from typing import Literal
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, StrictBool
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token

import database
from core import signup_store as store, rate_limit
from routers import facebook_signup

router = APIRouter()
router.include_router(facebook_signup.router)
STATE = "__Host-gerege-google"
PENDING = "__Host-gerege-registration"
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def google_enabled():
    return bool(store.enabled() and os.getenv("GOOGLE_CLIENT_ID", "").strip()
                and os.getenv("GOOGLE_CLIENT_SECRET", "").strip())


def redirect_uri():
    return store.base_url() + "/api/signup/google/callback"


def cookie(response, name, value, ttl):
    response.set_cookie(name, value, max_age=ttl, httponly=True, secure=True, samesite="lax")


def sign_in(response, pid):
    page = database.get_page(pid, mask_secrets=True)
    if not page or not page.get("is_active"):
        raise HTTPException(403, "Байгууллага идэвхгүй байна.")
    token = database.create_session(role="client", page_id=pid)
    store.put_ticket("owner", {"page_id": pid}, 72 * 3600, token=token)
    cookie(response, "session_token", token, 72 * 3600)
    cookie(response, PENDING, "", 0)
    database.record_audit_log("auth.google.success", page_id=pid, actor_role="client")


@router.get("/signup", include_in_schema=False)
def signup():
    return FileResponse(Path(__file__).resolve().parents[1] / "static" / "signup.html", headers=HEADERS)


@router.get("/api/signup/google/start")
def start(request: Request):
    if not google_enabled():
        raise HTTPException(503, "Google нэвтрэлт тохируулагдаагүй байна.")
    if rate_limit.check_request_limit(request, "auth_login"):
        raise HTTPException(429, "Нэг минутын дараа дахин оролдоно уу.")
    browser = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    nonce = secrets.token_urlsafe(32)
    state = store.put_ticket("google", dict(browser=browser, verifier=verifier, nonce=nonce), 600)
    query = urlencode(dict(
        client_id=os.environ["GOOGLE_CLIENT_ID"], redirect_uri=redirect_uri(),
        response_type="code", scope="openid email", state=state, nonce=nonce,
        prompt="select_account", code_challenge_method="S256",
        code_challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")))
    result = RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + query, 303, headers=HEADERS)
    cookie(result, STATE, browser, 600)
    return result


def verify_code(code, data):
    result = httpx.post("https://oauth2.googleapis.com/token", timeout=10, data={
        "code": code, "client_id": os.environ["GOOGLE_CLIENT_ID"],
        "client_secret": os.environ["GOOGLE_CLIENT_SECRET"], "redirect_uri": redirect_uri(),
        "grant_type": "authorization_code", "code_verifier": data["verifier"]})
    result.raise_for_status()
    claims = id_token.verify_oauth2_token(result.json()["id_token"], GoogleRequest(),
                                          audience=os.environ["GOOGLE_CLIENT_ID"])
    if (claims.get("nonce") != data["nonce"] or claims.get("email_verified") is not True
            or not isinstance(claims.get("sub"), str) or not claims["sub"].strip()):
        raise ValueError("Invalid identity")
    return claims["sub"]


@router.get("/api/signup/google/callback")
def callback(request: Request, state: str = "", code: str = ""):
    failure = RedirectResponse("/signup?error=google", 303, headers=HEADERS)
    cookie(failure, STATE, "", 0)
    if not google_enabled() or not state or not code:
        return failure
    data = store.take_ticket("google", state)
    if not data or not secrets.compare_digest(data["browser"].encode(), request.cookies.get(STATE, "").encode()):
        return failure
    try:
        subject = verify_code(code, data)
    except Exception:
        # Provider errors may include the code, token or credentials.
        return failure
    result = RedirectResponse("/signup", 303, headers=HEADERS)
    cookie(result, STATE, "", 0)
    old = request.cookies.get("session_token")
    if old:
        database.revoke_session(old)
    store.take_ticket("registration", request.cookies.get(PENDING))
    pid = store.workspace_for(subject)
    if pid:
        sign_in(result, pid)
    else:
        cookie(result, "session_token", "", 0)
        cookie(result, PENDING, store.put_ticket("registration", {"sub": subject}, 900), 900)
    return result


@router.get("/api/signup/me")
def me(request: Request, response: Response):
    response.headers.update(HEADERS)
    info = dict(google_enabled=google_enabled(), facebook_enabled=store.enabled() and facebook_signup.facebook_enabled(),
                signed_in=False, workspace_id=None, workspace_name=None, facebook_id=None, active=False)
    if store.enabled():
        if store.ticket_data("registration", request.cookies.get(PENDING)):
            info["signed_in"] = True
        else:
            try:
                pid = store.require_owner(request)
            except HTTPException as exc:
                if exc.status_code != 401:
                    raise
            else:
                info.update(store.status(pid), signed_in=True)
    return info


class Workspace(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    industry: Literal["shop", "cargo", "beauty", "restaurant", "education", "other"]


@router.post("/api/signup/workspace")
def workspace(request: Request, response: Response, body: Workspace):
    store.check_origin(request)
    name = body.name.strip()
    if not 2 <= len(name) <= 80 or not name.isprintable() or any(c in name for c in "<>"):
        raise HTTPException(422, "Нэрээ 2–80 тэмдэгтээр оруулна уу.")
    data = store.take_ticket("registration", request.cookies.get(PENDING))
    if not data:
        raise HTTPException(401, "Google бүртгэлээрээ дахин нэвтэрнэ үү.")
    category = {"beauty": "salon", "education": "course", "other": "general"}.get(body.industry, body.industry)
    pid = store.create_workspace(data["sub"], name, category)
    sign_in(response, pid)
    return {"workspace_id": pid}


class Activation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: StrictBool


@router.post("/api/signup/activate")
def activate(request: Request, body: Activation):
    pid = store.require_owner(request)
    store.set_active(pid, body.active)
    database.record_audit_log("signup.activate" if body.active else "signup.pause", page_id=pid, actor_role="client")
    return {"active": body.active}
