"""Small observations from simple rules, each explained by its own sentence. Dismissing one hides it for good (the month
is part of its key, so the same thing can be said again another month)."""
from datetime import timedelta
from statistics import median
from urllib.parse import urlencode

from . import reports as R
from . import rules
from . import schedules as S
from .scope import Scope


def _all(me: Scope) -> list[dict]:
    out, p = [], me.period()
    # a category well above its usual (a normal month of it, out of the last three)
    cats = {}
    for k in (0, 1, 2, 3):
        q = p.shift(-k)
        for c in R.categories(me, R.Range("1", [q], [q.shift(-1)])):
            if c["cat"]:
                cats.setdefault(c["cat"]["id"], {"cat": c["cat"], "n": [0, 0, 0, 0]})["n"][k] = c["amount"]
    for c in cats.values():
        now, usual = c["n"][0], median(c["n"][1:])
        if usual > 2000 and now >= usual * 1.4:
            out.append({"key": f"high:{p.key}:{c['cat']['id']}", "icon": c["cat"]["icon"], "weight": now - usual,
                        "text": f"{c['cat']['name']} is {round((now - usual) * 100 / usual)}% above your usual: {me.show(now)} so far, normally {me.show(int(usual))} in a month.",
                        "url": f"/transactions?m={p.key}&category={c['cat']['id']}"})
    # a subscription got more expensive
    since = (me.today - timedelta(days=60)).isoformat()
    for s in S.list_schedules(me, "subscription"):
        if s["live"] and len(s["prices"]) > 1 and s["prices"][-1][0] >= since and s["prices"][-1][1] > s["prices"][-2][1]:
            more = s["prices"][-1][1] - s["prices"][-2][1]
            out.append({"key": f"price:{s['id']}:{s['prices'][-1][0]}", "icon": "repeat", "weight": more, "url": "/repeating?show=subscription",
                        "text": f"{s['name']} went from {me.show(s['prices'][-2][1])} to {me.show(s['prices'][-1][1])}."})
    # things without a category
    n = me.value("""SELECT count(DISTINCT t.id) FROM tx t JOIN tx_split s ON s.tx_id = t.id WHERE t.user_id = :me AND t.deleted_at IS NULL AND t.kind = 'expense'
                    AND s.category_id IS NULL AND t.date BETWEEN :a AND :b""", {"a": p.start.isoformat(), "b": p.end.isoformat()})
    if n >= 5:
        out.append({"key": f"sort:{p.key}", "icon": "grid", "weight": 0, "text": f"{n} things this month have no category yet. Sorting them makes the charts more useful.",
                    "url": f"/transactions?m={p.key}&none=1"})
    for o in rules.offers(me, 2):
        out.append({"key": f"rule:{o['name'].lower()}"[:100], "icon": "bulb", "weight": 0, "url": f"/rules/new?{urlencode({'text': o['name'], 'category': o['category_id']})}",
                    "text": f"{o['open']} from “{o['name']}” still {'has' if o['open'] == 1 else 'have'} no category ({o['months']}). Put {'it' if o['open'] == 1 else 'them'} in {o['cat']} too?"})
    # something nice
    last = [f for f in R.flow(me, [p.shift(-k) for k in (3, 2, 1)]) if f["in"]]
    if len(last) == 3 and last[2]["kept"] > 0 and last[2]["rate"] > max(last[0]["rate"], last[1]["rate"]):
        out.append({"key": f"best:{last[2]['p'].key}", "icon": "sparkle", "weight": 1,
                    "text": f"in {last[2]['p'].month_name} you kept {last[2]['rate']}% of what came in, the most in three months ♡", "url": f"/charts/review?m={last[2]['p'].key}"})
    return out


def list_insights(me: Scope, most: int = 5) -> list[dict]:
    seen = {r[0] for r in me.rows("SELECT key FROM insight_seen WHERE user_id = :me")}
    return sorted((x for x in _all(me) if x["key"] not in seen), key=lambda x: -x["weight"])[:most]


def dismiss(me: Scope, key: str) -> None:
    me.conn.execute("INSERT OR IGNORE INTO insight_seen VALUES (?,?)", (me.uid, (key or "")[:100]))


