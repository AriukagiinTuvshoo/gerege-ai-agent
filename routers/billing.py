"""Platform billing is only available to the Google workspace owner."""
import os
import secrets
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, StrictBool

from core import subscriptions as sub, reply_meter, signup_store as store, rate_limit

router = APIRouter()
ROOT = "/api/signup/billing"


class Purchase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: Literal["plus", "pro", "ultra"]


class Preference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


def view(pid):
    return {"limits": reply_meter.LIMITS, "scheduler": bool(os.getenv("CRON_SECRET")), **sub.overview(pid), "usage": reply_meter.status(pid),
            "company": store.status(pid)["workspace_name"]}


@router.get("/billing", include_in_schema=False)
def screen():
    return FileResponse(Path(__file__).resolve().parents[1] / "static" / "billing.html",
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@router.get(ROOT)
def status(request: Request):
    return view(store.require_owner(request))


@router.post(ROOT + "/issue")
async def issue(request: Request, body: Purchase):
    pid = store.require_owner(request)
    if rate_limit.check_request_limit(request, "auth_login"):
        raise HTTPException(429, "Түр хүлээнэ үү.")
    await sub.issue(pid, body.plan)
    return view(pid)


@router.post(ROOT + "/check")
async def check(request: Request):
    pid = store.require_owner(request)
    if rate_limit.check_request_limit(request, "api_chat"):
        raise HTTPException(429, "Түр хүлээнэ үү.")
    with store.transaction() as cur:
        wait = sub.one(cur, "WHERE pending_owner=?", (pid,))
    if wait:
        await sub.verify(wait["reference"], pid)
    return view(pid)


@router.api_route(ROOT + "/callback", methods=["GET", "POST"])
async def callback(ref: str):
    if not await sub.verify(ref):
        return PlainTextResponse("NOT_CONFIRMED", status_code=503)
    return PlainTextResponse("SUCCESS")


@router.post(ROOT + "/automatic")
def preference(request: Request, body: Preference):
    pid = store.require_owner(request)
    with store.transaction() as cur:
        sub.lock_workspace(cur, pid)
        last = sub.one(cur, "WHERE page_id=? AND state='paid' ORDER BY ends DESC LIMIT 1", (pid,))
        if not last or (body.enabled and (last["ends"] <= sub.now() or last["refund_requested"]
                                          or not sub.selling() or not os.getenv("CRON_SECRET"))):
            raise HTTPException(409, "Автомат нэхэмжлэл идэвхжих боломжгүй байна.")
        cur.execute("UPDATE plan_invoices SET auto_invoice=? WHERE page_id=? AND (reference=? OR pending_owner=?)",
                    (int(body.enabled), pid, last["reference"], pid))
    return view(pid)


@router.post(ROOT + "/refund-request")
def refund_request(request: Request, ref: str):
    pid = store.require_owner(request)
    with store.transaction() as cur:
        sub.lock_workspace(cur, pid)
        cur.execute("""UPDATE plan_invoices SET refund_requested=COALESCE(refund_requested,?),auto_invoice=0
                       WHERE page_id=? AND state='paid' AND reference=?""", (sub.now(), pid, ref))
        if cur.rowcount != 1:
            raise HTTPException(404, "Төлбөр олдсонгүй.")
        cur.execute("UPDATE plan_invoices SET auto_invoice=0 WHERE pending_owner=?", (pid,))
    return view(pid)


@router.get(ROOT + "/renew")
async def renew(request: Request):
    secret = os.getenv("CRON_SECRET", "")
    if not secret or not secrets.compare_digest(request.headers.get("authorization", ""), "Bearer " + secret):
        raise HTTPException(403, "Зөвшөөрөлгүй.")
    if not sub.selling():
        return {"issued": 0}
    stamp = sub.now()
    with store.transaction() as cur:
        cur.execute("""SELECT i.page_id,i.plan FROM plan_invoices i JOIN pages p ON p.page_id=i.page_id
            WHERE i.state='paid' AND i.auto_invoice=1 AND p.is_active=1 AND i.refund_requested IS NULL
            AND i.ends BETWEEN ? AND ? AND NOT EXISTS
            (SELECT 1 FROM plan_invoices r WHERE r.pending_owner=i.page_id) ORDER BY i.ends LIMIT 20""",
                    (stamp - 3 * sub.DAY, stamp + 3 * sub.DAY))
        due = [(r[0], r[1]) for r in cur.fetchall()]
    issued = 0
    for pid, plan in due:
        try:
            await sub.issue(pid, plan, automatic=True)
            issued += 1
        except HTTPException:
            continue
    return {"issued": issued, "due": len(due)}
