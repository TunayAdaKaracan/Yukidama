"""The little API: `Authorization: Bearer yd_…`. Amounts are plain numbers with a point (3.5), in the main currency."""
import json
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import apikeys, budgets, quickadd, safe
from .. import schedules as S
from .. import transactions as T
from .. import wallets as W
from ..auth import client_ip, is_rate_limited, note_failure
from ..db import get_db, tx
from ..errors import Problem
from ..money import decimals
from ..scope import Scope

router = APIRouter(prefix="/api/v1")


class Refused(Exception):
    def __init__(self, status: int, text: str):
        self.status, self.text = status, text


def key_row(request: Request, conn):
    """The key this request came with and whose it is (the MCP server asks here too)."""
    ip = f"api:{client_ip(request)}"
    if is_rate_limited(ip, 20):
        raise Refused(429, "too many wrong keys. Try again in a few minutes.")
    how, _, key = request.headers.get("authorization", "").partition(" ")
    r = apikeys.user_of(conn, key.strip()) if how.lower() == "bearer" and key else None
    if not r:
        note_failure(ip)
        raise Refused(401, "that key doesn't work.")
    return r


def scope_of(conn, r) -> Scope:
    return Scope(conn, SimpleNamespace(id=r["user_id"], prefs=json.loads(r["prefs_json"] or "{}")))


def _person(right: str):
    def get(request: Request, conn=Depends(get_db)) -> Scope:
        r = key_row(request, conn)
        if not r[right]:
            raise Refused(403, f"this key isn't allowed to {'write' if right == 'can_write' else 'read'}.")
        return scope_of(conn, r)
    return get


def _n(me: Scope, amount: int):
    d = decimals(me.currency)
    return round(amount / 10 ** d, d) if d else amount


def _tx(me: Scope, t: dict) -> dict:
    return {"id": t["id"], "date": t["date"], "kind": t["kind"], "amount": _n(me, t["amount"]), "name": t["payee"], "account": t["account"]["name"],
            "to_account": t["to_account"]["name"] if t["to_account"] else None, "note": t["note"], "tags": [g["name"] for g in t["tags"]],
            "parts": [{"category": s["cat"], "amount": _n(me, s["amount"])} for s in t["splits"]]}


def usual_account(me: Scope) -> int | None:
    last = me.user.prefs.get("last_account")
    accounts = W.list_accounts(me)
    return next((a["id"] for a in accounts if a["id"] == last), None) or next((a["id"] for a in accounts if a["is_everyday"]), accounts[0]["id"] if accounts else None)


class Line(BaseModel):
    text: str = Field(max_length=300)


@router.post("/quick")
def quick(line: Line, me: Scope = Depends(_person("can_write"))):
    """{"text": "3,50 coffee @card #home yesterday"}"""
    v = quickadd.understand(me, line.text)
    if not v.get("account_id"):
        v["account_id"] = usual_account(me)
    with tx(me.conn):
        id_ = T.save(me, v)
        S.claim(me, id_)
        t = T.get(me, id_)
    return JSONResponse({"ok": True, "transaction": _tx(me, t), "text": f"saved: {me.show(abs(t['amount']))} {t['title']}"}, 201)


@router.get("/summary")
def summary(me: Scope = Depends(_person("can_read"))):
    with tx(me.conn):
        S.sync(me)
    return numbers(me)


def numbers(me: Scope) -> dict:
    s, p = safe.safe_to_spend(me), me.period()
    m = T.month_totals(me, p)
    return {"currency": me.currency, "month": p.key, "safe_to_spend": _n(me, s["amount"]), "per_day": _n(me, s["per_day"]), "until": s["until"].isoformat(),
            "spent": _n(me, m["spent"]), "received": _n(me, m["received"]),
            "due": [{"name": o["name"], "due_on": o["due_on"], "amount": _n(me, o["left"])} for o in S.month(me, p)["all"] if o["status"] == "due"],
            "budgets": [{"name": b["cat"]["name"] if b["cat"] else "the whole month", "left": _n(me, b["left"])} for b in budgets.overview(me, p)]}


@router.get("/transactions")
def transactions(request: Request, me: Scope = Depends(_person("can_read"))):
    """The same filters as the spending page: ?m=2026-03&category=4&q=coffee&page=2"""
    f = T.Filter.read(me, request.query_params)
    rows, more = T.search(me, f)
    return {"currency": me.currency, "transactions": [_tx(me, t) for t in rows], "more": more}


@router.get("/accounts")
def accounts(me: Scope = Depends(_person("can_read"))):
    return wallets_of(me)


def wallets_of(me: Scope) -> dict:
    return {"currency": me.currency, "accounts": [{"name": a["name"], "kind": a["kind"], "balance": _n(me, a["balance"]), "currency": a["currency"]} for a in W.list_accounts(me)]}


def answer(e: Exception) -> JSONResponse | None:
    if isinstance(e, Refused):
        return JSONResponse({"ok": False, "error": e.text}, e.status, headers={"WWW-Authenticate": "Bearer"} if e.status == 401 else None)
    if isinstance(e, Problem):
        return JSONResponse({"ok": False, "error": str(e)}, 422)
    return JSONResponse({"ok": False, "error": "no such thing."}, 404)
