"""Owner-only Facebook Login for Business. Configure a user access token flow."""
import hmac
import os
import re
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from core import signup_store as store
from core.field_crypto import decrypt_secret, encrypt_signup
from core.security import meta_verify_token_is_usable

PREFIX = "/api/signup/facebook"
router = APIRouter(prefix=PREFIX)
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
STATE = "__Host-gerege-fb-state"
CHOICES = "__Host-gerege-fb-pages"
TTL = 300


def _env(name, default=""):
    return os.getenv(name, default).strip()


def facebook_enabled() -> bool:
    return bool(
        store.enabled()
        and re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?/?", _env("PUBLIC_BASE_URL"))
        and re.fullmatch(r"[0-9]+", _env("META_APP_ID"))
        and re.fullmatch(r"[0-9]+", _env("META_LOGIN_CONFIG_ID"))
        and re.fullmatch(r"v[0-9]+\.[0-9]+", _env("META_GRAPH_API_VERSION", "v22.0"))
        and _env("META_APP_SECRET")
        and meta_verify_token_is_usable(_env("META_VERIFY_TOKEN"))
    )


def _owner(request):
    owner = store.require_owner(request)
    if not facebook_enabled():
        raise HTTPException(503, "Facebook холболтын тохиргоо дутуу байна.")
    return owner


def _redirect_uri():
    return _env("PUBLIC_BASE_URL").rstrip("/") + PREFIX + "/callback"


def _cookie(response, name, value, ttl=TTL):
    response.set_cookie(name, value, max_age=ttl, secure=True, httponly=True, samesite="lax")


@router.get("/start")
def start(request: Request):
    owner = _owner(request)
    nonce = secrets.token_urlsafe(32)
    state = store.put_ticket("fb_state", {"owner": owner, "nonce": nonce}, TTL)
    query = urlencode({
        "client_id": _env("META_APP_ID"), "config_id": _env("META_LOGIN_CONFIG_ID"),
        "response_type": "code", "redirect_uri": _redirect_uri(), "state": state,
    })
    version = _env("META_GRAPH_API_VERSION", "v22.0")
    response = RedirectResponse(f"https://www.facebook.com/{version}/dialog/oauth?{query}", headers=HEADERS)
    _cookie(response, STATE, nonce)
    _cookie(response, CHOICES, "", 0)
    return response


class GraphError(Exception):
    pass


async def _graph(client, path, token=None, form=None, **params):
    # Credentials never enter URL query strings, including httpx access logs.
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    version = _env("META_GRAPH_API_VERSION", "v22.0")
    try:
        response = await client.request(
            "POST" if form else "GET", f"https://graph.facebook.com/{version}/{path}",
            params=params, headers=headers, data=form,
        )
        data = response.json()
        if not response.is_success or not isinstance(data, dict) or "error" in data:
            raise GraphError
        return data
    except (httpx.HTTPError, ValueError, UnicodeError):
        raise GraphError from None


def _token(data):
    value = data.get("access_token") if isinstance(data, dict) else None
    if not isinstance(value, str) or not value or not value.isascii() or not re.fullmatch(r"[\w.~-]+", value):
        raise GraphError
    return value


async def _accounts(client, code):
    auth = {"client_id": _env("META_APP_ID"), "client_secret": _env("META_APP_SECRET")}
    short = _token(await _graph(client, "oauth/access_token", form={
        **auth, "code": code, "redirect_uri": _redirect_uri(),
    }))
    user = _token(await _graph(client, "oauth/access_token", form={
        **auth, "grant_type": "fb_exchange_token", "fb_exchange_token": short,
    }))
    perms = await _graph(client, "me/permissions", user)
    granted = {p.get("permission") for p in perms.get("data", []) if p.get("status") == "granted"}
    if not {"pages_show_list", "pages_messaging", "pages_manage_metadata", "pages_read_engagement"} <= granted:
        raise GraphError
    feed = {"pages_read_user_content", "pages_manage_engagement"} <= granted
    choices = {}
    cursor = {}
    for _ in range(10):
        batch = await _graph(client, "me/accounts", user, fields="id,name,category,access_token,tasks", limit=100, **cursor)
        for page in batch["data"]:
            pid = page.get("id")
            if not isinstance(pid, str) or not re.fullmatch("[0-9]{1,32}", pid):
                continue
            if "MANAGE" not in (page.get("tasks") or []) or not page.get("access_token"):
                continue
            # Show the category next to the name so the owner can tell similar Pages apart.
            name = str(page.get("name") or pid)
            category = str(page.get("category") or "").strip()
            choices[pid] = {
                "name": f"{name} · {category}" if category else name,
                "token": encrypt_signup(_token(page)), "feed": feed,
            }
        paging = batch.get("paging") or {}
        if not paging.get("next"):
            break
        # Never request a URL supplied by Graph, which may contain a token.
        cursor = {"after": paging["cursors"]["after"]}
    return choices


@router.get("/callback")
async def callback(request: Request, state: str = "", code: str = ""):
    owner = _owner(request)
    data = store.take_ticket("fb_state", state) if state else None
    if not data or data["owner"] != owner or not hmac.compare_digest(
        data["nonce"].encode(), request.cookies.get(STATE, "").encode()
    ):
        raise HTTPException(403, "Холболт хүчингүй байна. Дахин эхлүүлнэ үү.")
    ticket = ""
    if code and not request.query_params.get("error"):
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                choices = await _accounts(client, code)
            ticket = store.put_ticket("fb_pages", {
                "owner": owner, "choices": choices,
            }, TTL)
        except (GraphError, KeyError, TypeError, AttributeError):
            pass
    target = "/signup?step=facebook" + ("" if ticket else "&error=facebook")
    response = RedirectResponse(target, status_code=303, headers=HEADERS)
    _cookie(response, STATE, "", 0)
    _cookie(response, CHOICES, ticket, TTL if ticket else 0)
    return response


def _selection(request, consume=False):
    owner = _owner(request)
    key = request.cookies.get(CHOICES)
    data = store.ticket_data("fb_pages", key, consume=consume)
    if data and data["owner"] == owner:
        return data
    return None


@router.get("/pages")
def pages(request: Request):
    data = _selection(request)
    if not data:
        return JSONResponse({"pages": []}, headers=HEADERS)
    items = [{"id": pid, "name": page["name"]} for pid, page in data["choices"].items()]
    return JSONResponse({"pages": items}, headers=HEADERS)


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page_id: str = Field(pattern=r"^[0-9]{1,32}$")


@router.post("/connect")
async def connect(request: Request, body: Selection):
    selection = _selection(request, consume=True)
    pid = body.page_id
    if not selection or pid not in selection["choices"]:
        raise HTTPException(403, "Хуудасны эрх олдсонгүй. Facebook-ээр дахин холбогдоно уу.")
    owner = selection["owner"]
    token = decrypt_secret(selection["choices"][pid]["token"])
    if not token:
        raise HTTPException(403, "Facebook-ээр дахин холбогдоно уу.")
    try:
        store.assert_facebook_available(owner, pid)
        async with httpx.AsyncClient(timeout=10) as client:
            profile = await _graph(client, "me", token, fields="id")
            if profile.get("id") != pid:
                raise GraphError
            sub = await _graph(client, f"{pid}/subscribed_apps", token, form={
                "subscribed_fields": "messages,messaging_postbacks" + (
                    ",feed" if selection["choices"][pid].get("feed") else ""
                ),
            })
            if sub.get("success") is not True:
                raise GraphError
        store.bind_facebook(owner, pid, token)
    except ValueError:
        raise HTTPException(409, "Хуудас аль хэдийн холбогдсон байна.") from None
    except GraphError:
        raise HTTPException(502, "Хуудасны холболт амжилтгүй. Facebook эрхээ шалгаад дахин холбоно уу.") from None
    response = JSONResponse({"connected": True}, headers=HEADERS)
    _cookie(response, CHOICES, "", 0)
    return response
