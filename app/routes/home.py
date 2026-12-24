"""The home page and the first-visit setup."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from .. import budgets as B
from .. import categories as C
from .. import forecast as F
from .. import goals as G
from .. import insights
from .. import installments as I
from .. import people as P
from .. import safe
from .. import schedules as S
from .. import transactions as T
from .. import wallets as W
from ..auth import get_me, post_me
from ..db import tx
from ..errors import Problem
from ..money import CURRENCIES
from ..web import redirect, render

router = APIRouter()


@router.get("/")
def home(request: Request, me=Depends(get_me)):
    accounts = W.list_accounts(me)
    if not accounts and not me.user.prefs.get("onboarded"):
        return RedirectResponse("/welcome", status_code=303)
    with tx(me.conn):
        S.sync(me)
    accounts, p = W.list_accounts(me), me.period()
    checklist = S.month(me, p)
    due = [o for o in checklist["all"] if o["status"] == "due"]
    budgets = B.overview(me, p)
    tight = sorted((b for b in budgets), key=lambda b: -(b["pct"] + b["soon_pct"]))[:5]
    latest = T.details(me, me.rows("""SELECT * FROM tx WHERE user_id = :me AND deleted_at IS NULL AND date <= :today
                                      ORDER BY date DESC, id DESC LIMIT 7""", {"today": me.today.isoformat()}))
    debt, goals = I.debt(I.list_plans(me)), G.list_goals(me)
    ahead = F.look(me, 2) if any(a["is_everyday"] for a in accounts) else None
    past = p.shift(-1)
    review = past if p.day_number(me.today) <= 7 and T.month_totals(me, past)["spent"] else None
    return render(request, "home.html", {"goals": goals, "warning": next(iter(ahead["warnings"]), None) if ahead else None, "review": review,
                                         "insights": insights.list_insights(me, 2), "me": me, "accounts": accounts, "worth": W.net_worth(accounts, debt), "held": held(accounts, debt), "debt": debt, "p": p, "safe": safe.safe_to_spend(me, accounts),
                                         "month": T.month_totals(me, p), "before": T.month_totals(me, p.shift(-1)), "checklist": checklist, "due": due,
                                         "budgets": tight, "n_budgets": len(budgets), "latest": latest, "icons": W.KIND_ICONS})


BANKS = ("bank", "savings")
REST = (("cash", "cash"), ("credit_card", "cards"), ("asset", "things you own"))


def held(accounts: list[dict], debt: int) -> dict:
    """The net-worth panel: bank and savings accounts one by one, and the rest of the total in one line."""
    counted = [a for a in accounts if a["in_net_worth"]]
    rest = [{"name": name, "amount": sum(a["balance"] for a in counted if a["kind"] == kind)}
            for kind, name in REST if any(a["kind"] == kind for a in counted)]
    if debt:
        rest.append({"name": "installments", "amount": -debt})
    own = sum(a["balance"] for a in counted if a["balance"] > 0)  # the same split as the accounts page
    return {"banks": [a for a in counted if a["kind"] in BANKS], "rest": rest, "own": own, "owe": own - W.net_worth(accounts, debt)}


@router.get("/welcome")
def welcome(request: Request, me=Depends(get_me), values: dict | None = None):
    return _welcome(request, me, {})


def _welcome(request, me, ctx: dict, status: int = 200):
    return render(request, "welcome.html", {"me": me, "currencies": CURRENCIES, "starter": C.STARTER, "starter_income": C.STARTER_INCOME,
                                            "has_accounts": bool(W.list_accounts(me, archived=True)), "v": {}, **ctx}, status)


@router.post("/welcome")
def welcome_save(request: Request, me=Depends(post_me)):
    f = me.form
    if f.get("skip"):
        P.set_prefs(me.conn, me.user, onboarded=True)
        return redirect("/")
    try:
        with tx(me.conn):
            values = {"number_format": f.get("number_format"), "month_start_day": _day(f.get("month_start_day")), "onboarded": True}
            if not W.list_accounts(me, archived=True):
                values["currency"] = f.get("currency")
            P.set_prefs(me.conn, me.user, **values)
            me.__init__(me.conn, me.user)  # read the new preferences
            me.form = f
            if (f.get("name") or "").strip():
                W.create(me, {"name": f.get("name"), "kind": "bank", "color": "ice", "opening_balance": f.get("opening_balance"),
                              "is_everyday": "1", "in_net_worth": "1"})
            C.add_starter(me, f.getlist("starter"))
    except Problem as e:
        return _welcome(request, me, {"error": str(e), "v": f, "ticked": f.getlist("starter")}, 422)
    return redirect("/", "all set! Press N any time to add something.")


def _day(text) -> int:
    try:
        return int(text or 1)
    except ValueError:
        raise Problem("a month can start on day 1 to 28.")
