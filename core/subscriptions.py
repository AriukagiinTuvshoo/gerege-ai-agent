"""A paid 30-day entitlement is granted only after provider verification."""
import json
import os
import secrets
import time
from fastapi import HTTPException

import fintech_service as qpay
from core.field_crypto import encrypt_signup, decrypt_secret
from core.signup_store import transaction, base_url, enabled

DAY = 86400
TERM = 30 * DAY
PRICES = {"plus": 59000, "pro": 149000, "ultra": 349000}
FIELDS = ("reference", "plan", "amount", "state", "starts", "ends", "auto_invoice",
          "provider_invoice", "checkout", "refund_requested", "created")
SELECT = "SELECT " + ",".join(FIELDS) + " FROM plan_invoices "


def now():
    return int(time.time())


def credentials():
    return tuple(os.getenv("BILLING_QPAY_" + k, "").strip()
                 for k in ("USERNAME", "PASSWORD", "INVOICE_CODE"))


def connected():
    return enabled() and all(credentials()) and qpay.QPAY_BASE_URL == "https://merchant.qpay.mn/v2"


def selling():
    return connected() and os.getenv("BILLING_ENABLED") == "1"


def one(cur, clause, params):
    cur.execute(SELECT + clause, params)
    row = cur.fetchone()
    return dict(zip(FIELDS, row)) if row else None


def entitlement(pid):
    if not str(pid).startswith("org_"):
        return None
    stamp = now()
    with transaction() as cur:
        cur.execute("""SELECT plan,starts FROM plan_invoices WHERE page_id=? AND state='paid'
                       AND starts<=? AND ends>? ORDER BY starts DESC LIMIT 1""", (pid, stamp, stamp))
        row = cur.fetchone()
    if row:
        # Existing period column holds seven characters. An epoch in minutes fits.
        return row[0], hex(int(row[1]) // 60)[2:]
    if selling():
        return "free", None
    return None


def overview(pid):
    with transaction() as cur:
        last = one(cur, "WHERE page_id=? AND state='paid' ORDER BY ends DESC LIMIT 1", (pid,))
        wait = one(cur, "WHERE pending_owner=?", (pid,))
    def public(row):
        if not row:
            return None
        return {k: row[k] for k in ("reference", "plan", "amount", "starts", "ends",
                                    "state", "auto_invoice", "refund_requested")}
    pending = public(wait)
    if wait and wait["checkout"]:
        data = json.loads(decrypt_secret(wait["checkout"]))
        pending["qr"] = qpay.generate_qr_image(data["qr"])[0]
        pending["links"] = data["links"]
    return dict(enabled=selling(), prices=PRICES, pending=pending, last=public(last), now=now())


def lock_workspace(cur, pid):
    cur.execute("UPDATE signup_workspaces SET active=active WHERE page_id=?", (pid,))
    if cur.rowcount != 1:
        raise HTTPException(404, "Байгууллага олдсонгүй.")


async def issue(pid, plan, automatic=False):
    if not selling():
        raise HTTPException(503, "Багцын төлбөр хараахан нээгдээгүй.")
    if plan not in PRICES:
        raise HTTPException(422, "Багцаа шалгана уу.")
    ref = "GB" + secrets.token_hex(13)
    stamp = now()
    with transaction() as cur:
        lock_workspace(cur, pid)
        last = one(cur, "WHERE page_id=? AND state='paid' ORDER BY ends DESC LIMIT 1", (pid,))
        if automatic and (not last or not last["auto_invoice"] or last["plan"] != plan
                          or last["ends"] < stamp - 3 * DAY):
            return
        if last and last["ends"] > stamp + 3 * DAY:
            raise HTTPException(409, "Сүүлийн 3 хоногт сунгах боломжтой.")
        if one(cur, "WHERE pending_owner=?", (pid,)):
            raise HTTPException(409, "Өмнөх нэхэмжлэхээ шалгана уу.")
        cur.execute("""INSERT INTO plan_invoices
            (reference,page_id,pending_owner,plan,amount,state,created,auto_invoice)
            VALUES (?,?,?,?,?,'creating',?,?)""",
                    (ref, pid, pid, plan, PRICES[plan], stamp, int(automatic)))
    user, password, code = credentials()
    token = await qpay.get_qpay_token(user, password)
    if not token:
        with transaction() as cur:
            cur.execute("UPDATE plan_invoices SET state='failed',pending_owner=NULL WHERE reference=?", (ref,))
        raise HTTPException(503, "QPay холболт амжилтгүй. Дахин оролдоно уу.")
    data = await qpay.create_qpay_invoice_live(
        token, code, ref, PRICES[plan], "Gerege AI " + plan + " 30 days",
        base_url() + "/api/signup/billing/callback?ref=" + ref)
    # Unknown provider outcome must never mint a second invoice on retry.
    if not isinstance(data, dict) or not data.get("invoice_id") or not data.get("qr_text"):
        with transaction() as cur:
            cur.execute("UPDATE plan_invoices SET state='review' WHERE reference=?", (ref,))
        raise HTTPException(502, "QPay хариу тодорхойгүй. Дэмжлэгээр шалгуулна уу.")
    links = [{"name": str(link.get("description") or link.get("name") or "Банк")[:64],
              "href": link["link"]} for link in (data.get("urls") or [])[:40]
             if isinstance(link, dict) and isinstance(link.get("link"), str)
             and link["link"].startswith(("https://", "khanbank://", "socialpay://",
                                          "tdbbank://", "statebank://", "qpay://", "xacbank://"))]
    checkout = encrypt_signup(json.dumps(dict(qr=data["qr_text"], links=links)))
    with transaction() as cur:
        cur.execute("""UPDATE plan_invoices SET provider_invoice=?,checkout=?,state='pending'
                       WHERE reference=? AND state='creating'""", (str(data["invoice_id"]), checkout, ref))


async def verify(ref, owner=None):
    with transaction() as cur:
        cur.execute("""SELECT page_id,state,provider_invoice,amount FROM plan_invoices
                       WHERE reference=?""", (ref,))
        row = cur.fetchone()
    if not row or not row[0] or (owner is not None and row[0] != owner):
        raise HTTPException(404, "Нэхэмжлэх олдсонгүй.")
    pid, state, remote, amount = row
    if state == "paid":
        return True
    if state != "pending" or not remote or not connected():
        return False
    token = await qpay.get_qpay_token(*credentials()[:2])
    if not token:
        return False
    result = await qpay.check_qpay_payment_live_detailed(token, remote, amount, "MNT")
    payment = result.get("provider_payment_id")
    if (not result.get("verified") or not payment or result.get("paid_amount") != amount
            or result.get("currency") != "MNT"):
        return False
    with transaction() as cur:
        lock_workspace(cur, pid)
        invoice = one(cur, "WHERE page_id=? AND reference=?", (pid, ref))
        if invoice["state"] == "paid":
            return True
        if invoice["state"] != "pending" or invoice["provider_invoice"] != remote:
            return False
        cur.execute("""INSERT INTO notification_locks (idempotency_key,channel)
                       VALUES (?,'qpay') ON CONFLICT (idempotency_key) DO NOTHING""",
                    ("qpay_provider:" + str(payment),))
        if cur.rowcount != 1:
            return False
        cur.execute("SELECT MAX(ends) FROM plan_invoices WHERE page_id=? AND state='paid'", (pid,))
        start = max(now(), cur.fetchone()[0] or 0)
        cur.execute("""UPDATE plan_invoices SET starts=?,ends=?,state='paid',pending_owner=NULL,
                       checkout=NULL,provider_payment=? WHERE reference=? AND page_id=?""",
                    (start, start + TERM, payment, ref, pid))
        cur.execute("UPDATE plan_invoices SET auto_invoice=0 WHERE page_id=? AND reference<>?", (pid, ref))
    return True
