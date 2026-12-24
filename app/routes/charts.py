"""Charts, the month and year in review, and the look ahead."""
from fastapi import APIRouter, Depends, Request

from .. import categories as C
from .. import charts as K
from .. import forecast as F
from .. import insights
from .. import installments as I
from .. import reports as R
from .. import schedules as S
from .. import transactions as T
from ..auth import get_me, post_me
from ..db import tx
from ..errors import Problem
from ..web import back, redirect, render

router = APIRouter()


def _short(p) -> str:
    return f"’{p.key[2:4]}" if p.key.endswith("-01") else f"{p.start:%b}".lower()  # January is written as its year


@router.get("/charts")
def page(request: Request, me=Depends(get_me)):
    q = request.query_params
    r = R.pick_range(me, q)
    flow, cats = R.flow(me, r.periods), R.categories(me, r)
    all_cats = C.list_categories(me, "expense")
    one = next((c["id"] for c in all_cats if str(c["id"]) == q.get("category")), None) or next((x["cat"]["id"] for x in cats if x["cat"]), None)
    last = r.periods[-1]
    run, worth = R.running(me, last), R.worth(me, r.periods)
    # charts count what happened up to today, so their links stop there too (not at things written down for later)
    month = lambda p, x="": f"/transactions?m={p.key}{x}" if p.end <= me.today else f"/transactions?start={p.start}&end={min(p.end, me.today)}{x}"
    days = [f"day {i + 1}" for i in range(run["days"])]
    ctx = {
        "flow": K.columns(me, [{"label": _short(f["p"]), "long": f["p"].name, "values": [f["in"], f["out"]], "url": month(f["p"]),
                                "note": f"kept {me.show(f['kept'])}" if f["kept"] >= 0 else f"{me.show(-f['kept'])} more out than in"} for f in flow], ["came in", "spent"]),
        "fixed": K.columns(me, [{"label": _short(f["p"]), "long": f["p"].name, "values": [f["fixed"], f["free"]], "url": month(f["p"], "&kind=expense")} for f in flow],
                           ["fixed", "flexible"], stacked=True, colors=("c", "b")),
        "running": K.lines(me, days, [{"name": last.month_name, "values": run["this"], "c": "b", "area": True}, {"name": last.shift(-1).month_name, "values": run["last"], "c": "c"},
                                      {"name": "your average", "values": run["usual"], "c": "a", "dash": True}], [(i, str(i + 1)) for i in range(0, run["days"], 5)]) if run["this"] else None,
        "category": K.columns(me, [{"label": _short(p), "long": p.name, "values": [n], "url": month(p, f"&category={one}")} for p, n in zip(r.periods, R.over_time(me, r.periods, one))],
                              ["spent"], colors=("b",)) if one else None}
    if len(worth) > 1:
        ctx["worth"] = K.lines(me, [w["p"].name for w in worth], [{"name": "net worth", "values": [w["net"] for w in worth], "c": "a", "area": True}],
                               [(i, _short(w["p"])) for i, w in enumerate(worth) if i % max(1, len(worth) // 8) == 0])
        for p, w in zip(ctx["worth"]["points"], worth):
            p["tip"] = [("net worth", w["net"], "a"), ("you own", w["own"], "none"), ("you owe", w["owe"], "none")]
    rates = [f for f in flow if f["rate"] is not None]
    if len(rates) > 1:
        ctx["rate"] = K.lines(me, [f["p"].name for f in rates], [{"name": "kept", "values": [max(-100, f["rate"]) for f in rates], "c": "a"}],
                              [(i, _short(f["p"])) for i, f in enumerate(rates) if i % max(1, len(rates) // 8) == 0], money=False)
    where = f"start={r.start}&end={min(r.end, me.today)}&kind=expense"
    return render(request, "charts.html", {
        "me": me, "r": r, "ranges": R.RANGES, "rows": flow, "cats": cats, "biggest": max([c["amount"] for c in cats], default=0), "where": where, "worth_rows": worth, "rate_rows": rates,
        "sum_in": sum(f["in"] for f in flow), "sum_out": sum(f["out"] for f in flow), "all_cats": all_cats, "chosen": one, "rivers": R.rivers(R.sources(me, r), cats),
        "heat": T.heat(me, last), "last": last, "payees": R.top(me, r, "payee"), "tags": R.top(me, r, "tag"), "insights": insights.list_insights(me), "run": run, "k": ctx,
        "dates": {"from": r.periods[0].key, "to": last.key}})


@router.get("/charts/review")
def review(request: Request, m: str = "", me=Depends(get_me)):
    p = me.period(m or None)
    if p.key > me.period().key:
        raise Problem("that month hasn't happened yet.")
    return render(request, "review.html", {"me": me, "r": R.review(me, p), "p": p, "is_now": p.key == me.period().key})


@router.get("/charts/year")
def year(request: Request, y: str = "", me=Depends(get_me)):
    now = int(me.period().key[:4])
    n = int(y) if y.isdigit() and 1990 <= int(y) <= now else now
    r = R.year(me, n)
    chart = K.columns(me, [{"label": _short(f["p"]), "long": f["p"].name, "values": [f["in"], f["out"]], "url": f"/charts/review?m={f['p'].key}"} for f in r["months"]], ["came in", "spent"])
    return render(request, "year.html", {"me": me, "r": r, "chart": chart, "now": now, "biggest": max([c["amount"] for c in r["cats"]], default=0)})


@router.post("/insights/dismiss")
def dismiss(request: Request, me=Depends(post_me)):
    insights.dismiss(me, me.form.get("key"))
    return redirect(back(request, "/charts"))


# ---------------------------------------------------------------- look ahead
def ahead_chart(me, f: dict) -> dict:
    days = f["days"]
    step = 1 if len(days) <= 100 else 3 if len(days) <= 200 else 7
    keep = [i for i in range(len(days)) if i % step == 0 or i == len(days) - 1 or days[i] is f["lowest"]]
    shown = [days[i] for i in keep]
    ticks, seen = [], None
    for i, d in enumerate(shown):
        if seen is not None and d["date"].month != seen:
            ticks.append((i, f"{d['date']:%b}".lower()))
        seen = d["date"].month
    series = [{"name": "expected", "values": [d["mid"] for d in shown], "c": "c"}]
    if not f["learning"]:
        series.append({"name": "only what's planned", "values": [d["known"] for d in shown], "c": "a", "dash": True})
    return K.lines(me, [f"{d['date'].day} {d['date']:%b}".lower() for d in shown], series, ticks or [(0, "today")],
                   band=([d["low"] for d in shown], [d["high"] for d in shown]) if not f["learning"] else None)


@router.get("/ahead")
def ahead(request: Request, months: str = "3", m: str = "", me=Depends(get_me)):
    with tx(me.conn):
        S.sync(me)
    n = int(months) if months in ("1", "3", "6", "12") else 3
    f, now = F.look(me, n), me.period()
    p = me.period(m) if m else now.shift(1)
    if not now.key <= p.key <= now.shift(24).key:
        p = now.shift(1)
    plans = [d for d in I.list_plans(me) if d["live"] and d["kind"] == "loan"]
    from .. import wallets as W
    cards = [a for a in W.list_accounts(me) if a["kind"] == "credit_card" and a["balance"] < 0]
    return render(request, "ahead.html", {"me": me, "f": f, "n": n, "chart": ahead_chart(me, f), "p": p, "month": F.month_preview(me, p), "first": now.key, "last": now.shift(24).key,
                                          "n_debts": len(plans) + len(cards)})


@router.get("/ahead/afford")
def afford(request: Request, me=Depends(get_me)):
    if not request.query_params:  # opened on its own: the form is on "look ahead"
        return redirect("/ahead")
    try:
        got, error = F.afford(me, request.query_params), ""
    except Problem as e:
        got, error = None, str(e)
    return render(request, "afford.html", {"me": me, "x": got, "error": error, "q": request.query_params,
                                           "chart": ahead_chart(me, got["after"]) if got else None})


@router.get("/ahead/debts")
def debts(request: Request, me=Depends(get_me)):
    """The pay-off planner. Everything is in the address: nothing is saved."""
    from .. import wallets as W
    q = request.query_params
    rows, error, plans = [], "", None
    if "name" in q:
        for name, owed, rate, low in list(zip(q.getlist("name"), q.getlist("owed"), q.getlist("rate"), q.getlist("minimum")))[:12]:
            if owed.strip() or name.strip():
                rows.append({"name": name[:60], "owed": owed[:30], "rate": rate[:10], "minimum": low[:30]})
    else:
        for d in I.list_plans(me):
            if d["live"]:
                rows.append({"name": d["name"], "owed": me.plain(d["owed"]), "rate": f"{(d['interest_bp'] or 0) / 100:g}", "minimum": me.plain(d["monthly"])})
        for a in W.list_accounts(me):
            if a["kind"] == "credit_card" and a["balance"] < 0:
                rows.append({"name": a["name"], "owed": me.plain(-a["balance"]), "rate": "", "minimum": me.plain(max(-a["balance"] // 20, 1))})
    try:
        parsed = [{"name": r["name"].strip() or "a debt", "owed": me.parse(r["owed"]), "bp": I.rate_bp(r["rate"]), "minimum": me.parse(r["minimum"] or "0", zero=True)} for r in rows]
        extra = me.parse(q.get("extra") or "0", zero=True)
        if parsed:
            plans = {how: F.pay_off(parsed, extra, how) for how in ("snowball", "avalanche")}
            plans["none"] = F.pay_off(parsed, 0, "avalanche")
    except Problem as e:
        error = str(e)
    return render(request, "debts.html", {"me": me, "rows": rows, "extra": q.get("extra") or "", "plans": plans, "error": error, "months_from": lambda n: _month_from(me, n)})


def _month_from(me, n: int | None) -> str:
    from ..periods import MONTHS, add_months
    if n is None:
        return "never"
    y, m = add_months(me.today.year, me.today.month, n)
    return f"{MONTHS[m - 1]} {y}"


