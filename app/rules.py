"""Rules: "the name contains … → this category". They fill in what was left open; they never change what someone chose."""
from datetime import date

from .errors import Problem
from .scope import Scope, fold


def _all(me: Scope):
    # the longest text first: "amazon prime" before "amazon"
    return me.rows("SELECT r.*, c.name AS cat, c.kind AS cat_kind, c.icon, c.color, a.name AS other FROM rule r LEFT JOIN category c ON c.id = r.category_id "
                   "LEFT JOIN account a ON a.id = r.other_account_id WHERE r.user_id = :me ORDER BY length(r.text) DESC, r.id")


def list_rules(me: Scope) -> list[dict]:
    return sorted((dict(r) for r in _all(me)), key=lambda r: r["text"])


def find(me: Scope, text: str | None, kind: str, rules=None, transfers: bool = False):
    """The rule for this name, if there is one. Rules about transfers only count for bank files."""
    key = fold(text or "")
    if not key:
        return None
    for r in rules if rules is not None else _all(me):
        if r["text"] in key and (transfers if r["other_account_id"] else not r["cat_kind"] or r["cat_kind"] == kind):
            return r
    return None


def save(me: Scope, form, id_: int | None = None) -> int:
    text = fold(form.get("text") or "")[:80]
    if len(text) < 2:
        raise Problem("which name? At least two letters.")
    cat = me.pick("category", form.get("category_id"), required=False)
    other = me.pick("account", form.get("other_account_id"), required=False)
    rename = (form.get("rename") or "").strip()[:80]
    if other:
        cat, rename = None, ""
    if not (cat or other or rename):
        raise Problem("what should happen? Pick a category, a nicer name or an account.")
    if me.value("SELECT 1 FROM rule WHERE user_id = :me AND text = :t AND id != :id", {"t": text, "id": id_ or 0}):
        raise Problem(f"there's already a rule for “{text}”.")
    v = {"text": text, "category_id": cat["id"] if cat else None, "other_account_id": other["id"] if other else None, "rename": rename}
    if id_:
        me.update("rule", id_, **v)
        return id_
    return me.insert("rule", **v)


def would_change(me: Scope, text: str, category_id: int | None, limit: int = 500) -> list[dict]:
    """Things already written down that the rule fits and that have no category yet."""
    from . import transactions as T
    key = fold(text or "")
    if len(key) < 2 or not category_id:
        return []
    kind = me.one("category", category_id)["kind"]
    hits = [p["id"] for p in me.rows("SELECT id, name FROM payee WHERE user_id = :me") if key in fold(p["name"])]
    if not hits:
        return []
    return T.details(me, me.rows(f"""SELECT t.* FROM tx t WHERE t.user_id = :me AND t.deleted_at IS NULL AND t.kind = :k AND t.payee_id IN ({','.join(map(str, hits))})
        AND (SELECT count(*) FROM tx_split s WHERE s.tx_id = t.id) = 1 AND EXISTS (SELECT 1 FROM tx_split s WHERE s.tx_id = t.id AND s.category_id IS NULL)
        ORDER BY t.date DESC LIMIT :n""", {"k": kind, "n": limit}))


def apply(me: Scope, id_: int, ids: list) -> int:
    from . import transactions as T
    r = me.one("rule", id_)
    fits = {t["id"] for t in would_change(me, r["text"], r["category_id"])}
    ids = [int(i) for i in ids if str(i).isdigit() and int(i) in fits]
    return T.bulk(me, ids, "category", {"category_id": r["category_id"]}) if ids else 0


def offers(me: Scope, most: int = 3) -> list[dict]:
    """Names that were put in the same category again and again, while others with that name still have none."""
    rules = _all(me)
    got = me.rows("""SELECT p.name, s.category_id, c.name AS cat, c.kind, count(*) AS n FROM tx t JOIN tx_split s ON s.tx_id = t.id JOIN payee p ON p.id = t.payee_id
                     JOIN category c ON c.id = s.category_id WHERE t.user_id = :me AND t.deleted_at IS NULL GROUP BY t.payee_id, s.category_id HAVING count(*) >= 2 ORDER BY 5 DESC""")
    seen, out = set(), []
    for r in got:
        if r["name"] in seen or find(me, r["name"], r["kind"], rules):
            continue
        seen.add(r["name"])
        open_ = would_change(me, r["name"], r["category_id"])
        if open_:
            months = [f"{date.fromisoformat(d + '-01'):%B %Y}" for d in sorted({t["date"][:7] for t in open_})]
            out.append({**dict(r), "open": len(open_), "months": months[0] if len(months) == 1 else f"{months[0]} to {months[-1]}"})
        if len(out) == most:
            break
    return out
