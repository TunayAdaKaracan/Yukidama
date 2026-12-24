"""Categories (one level of subcategories), tags and payees. All belong to one person; nothing is added by itself."""
from .errors import Problem
from .scope import Scope, fold

ICONS = ("paw", "home", "cart", "cup", "bowl", "bus", "bolt", "phone", "heart", "shirt", "gift", "book", "music", "film", "game",
         "plane", "pill", "wrench", "coin", "jar", "card", "bank", "snow", "sparkle", "user", "calendar", "box", "globe")
COLORS = ("ice", "fox", "pink", "mint", "lav", "cream")
TYPES = {"need": "a need", "want": "a want", "saving": "savings"}

STARTER = [  # offered in the setup, never added without a tick: (name, icon, colour, type)
    ("groceries", "cart", "mint", "need"), ("home", "home", "ice", "need"), ("bills", "bolt", "cream", "need"),
    ("transport", "bus", "lav", "need"), ("health", "pill", "pink", "need"), ("eating out", "bowl", "fox", "want"),
    ("coffee", "cup", "cream", "want"), ("fun", "game", "lav", "want"), ("subscriptions", "film", "ice", "want"),
    ("clothes", "shirt", "pink", "want"), ("gifts", "gift", "pink", "want"), ("travel", "plane", "ice", "want"),
    ("learning", "book", "mint", "need")]
STARTER_INCOME = [("salary", "coin", "mint"), ("other income", "sparkle", "fox")]


def list_categories(me: Scope, kind: str | None = None) -> list[dict]:
    """Parents with their children right after them (`depth` 0 or 1)."""
    rows = [dict(r) for r in me.rows("SELECT * FROM category WHERE user_id = :me ORDER BY kind, sort, name COLLATE NOCASE")
            if kind in (None, r["kind"])]
    ids = {r["id"] for r in rows}
    out = []
    for r in rows:
        if r["parent_id"] in ids:
            continue
        out.append({**r, "depth": 0})
        out += [{**c, "depth": 1} for c in rows if c["parent_id"] == r["id"]]
    return out


def family(me: Scope, id_: int) -> list[int]:
    """A category and its subcategories."""
    return [r["id"] for r in me.rows("SELECT id FROM category WHERE user_id = :me AND (id = :id OR parent_id = :id)", {"id": id_})]


def save(me: Scope, id_: int | None, form) -> int:
    name = (form.get("name") or "").strip()[:40]
    if not name:
        raise Problem("give the category a name.")
    old = me.one("category", id_) if id_ else None
    kind = old["kind"] if old else form.get("kind", "expense")
    if kind not in ("expense", "income"):
        raise Problem("is it for spending or for income?")
    parent = me.pick("category", form.get("parent_id"), required=False)
    if parent:
        if parent["kind"] != kind or parent["parent_id"] or parent["id"] == id_:
            raise Problem("that can't be the parent category.")
        if old and len(family(me, id_)) > 1:
            raise Problem("this one has subcategories, so it can't go inside another.")
    pid = parent["id"] if parent else None
    for r in me.rows("SELECT id, name, parent_id FROM category WHERE user_id = :me AND kind = :k", {"k": kind}):
        if r["id"] != id_ and r["parent_id"] == pid and fold(r["name"]) == fold(name):
            raise Problem(f"you already have a category called “{r['name']}”.")
    v = {"name": name, "parent_id": pid, "icon": form.get("icon") if form.get("icon") in ICONS else "paw",
         "color": form.get("color") if form.get("color") in COLORS else "ice",
         "type": form.get("type") if form.get("type") in TYPES and kind == "expense" else None}
    if id_:
        me.update("category", id_, **v)
        if name != old["name"]:
            _reindex(me, "SELECT tx_id FROM tx_split WHERE category_id = :c", id_)
        return id_
    return me.insert("category", kind=kind, sort=100, **v)


def _reindex(me: Scope, sql: str, id_: int) -> None:
    """Transactions are found by their category and tag names too: those that carry one that changed."""
    from .transactions import reindex
    for (t,) in me.rows(f"SELECT DISTINCT t.id FROM tx t WHERE t.user_id = :me AND t.id IN ({sql})", {"c": id_}):
        reindex(me, t)


def add_starter(me: Scope, names: list[str]) -> None:
    have = {(c["kind"], fold(c["name"])) for c in list_categories(me)}
    for n, (name, icon, color, type_) in enumerate(STARTER):
        if name in names and ("expense", name) not in have:
            me.insert("category", name=name, kind="expense", icon=icon, color=color, type=type_, sort=n)
    for n, (name, icon, color) in enumerate(STARTER_INCOME):
        if name in names and ("income", name) not in have:
            me.insert("category", name=name, kind="income", icon=icon, color=color, sort=n)


def delete(me: Scope, id_: int, move_to=None) -> None:
    """Remove a category. Its entries go to another one, or become "no category"."""
    cat = me.one("category", id_)
    if len(family(me, id_)) > 1:
        raise Problem("move or delete its subcategories first.")
    to = me.pick("category", move_to, required=False)
    if to and (to["id"] == id_ or to["kind"] != cat["kind"]):
        raise Problem("entries can't move there.")
    was = [r[0] for r in me.rows("SELECT DISTINCT t.id FROM tx t JOIN tx_split s ON s.tx_id = t.id WHERE t.user_id = :me AND s.category_id = :c", {"c": id_})]
    if to:
        for table in ("tx_split", "schedule", "rule"):
            me.conn.execute(f"UPDATE {table} SET category_id = ? WHERE category_id = ?", (to["id"], id_))
    else:  # a rule that also renames keeps doing that; one with nothing left to do goes (the table would delete them all)
        me.conn.execute("UPDATE rule SET category_id = NULL WHERE user_id = ? AND category_id = ? AND rename != ''", (me.uid, id_))
    me.delete("category", id_)
    from .transactions import reindex
    for t in was:
        reindex(me, t)


# ---------------------------------------------------------------- payees
def payee_id(me: Scope, name: str) -> int | None:
    name = " ".join((name or "").split())[:80]
    if not name:
        return None
    key = fold(name)
    return me.value("SELECT id FROM payee WHERE user_id = :me AND key = :k", {"k": key}) or me.insert("payee", name=name, key=key)


def payees(me: Scope, limit: int = 400) -> list[dict]:
    """Payees with the category last used for each, most recent first: the form guesses with this."""
    return [dict(r) for r in me.rows(
        """SELECT p.name, max(t.date || printf('%012d', t.id)) AS last, t.kind,
              (SELECT s.category_id FROM tx_split s WHERE s.tx_id = t.id ORDER BY s.id LIMIT 1) AS category_id
            FROM payee p JOIN tx t ON t.payee_id = p.id AND t.deleted_at IS NULL AND t.kind IN ('expense','income')
            WHERE p.user_id = :me GROUP BY p.id ORDER BY last DESC LIMIT :n""", {"n": limit})]


# ---------------------------------------------------------------- tags
def list_tags(me: Scope):
    return me.rows("""SELECT g.*, (SELECT count(*) FROM tx_tag tt JOIN tx t ON t.id = tt.tx_id
                                   WHERE tt.tag_id = g.id AND t.deleted_at IS NULL) AS n
                      FROM tag g WHERE g.user_id = :me ORDER BY g.name COLLATE NOCASE""")


def _tag_name(text: str) -> str:
    return "-".join((text or "").strip().lstrip("#").split())[:30]


def tag_ids(me: Scope, text: str) -> list[int]:
    """"holiday, rome" -> ids, making the new ones."""
    have = {fold(t["name"]): t["id"] for t in me.rows("SELECT id, name FROM tag WHERE user_id = :me")}
    out = []
    for name in map(_tag_name, (text or "").split(",")):
        if not name:
            continue
        if len(out) == 20:  # as many as one entry takes: none past that is made
            break
        key = fold(name)
        if key not in have:
            have[key] = me.insert("tag", name=name, color=COLORS[len(have) % len(COLORS)])
        if have[key] not in out:
            out.append(have[key])
    return out


def save_tag(me: Scope, id_: int, name: str, color: str) -> None:
    me.one("tag", id_)
    name = _tag_name(name)
    if not name:
        raise Problem("give the tag a name.")
    for t in me.rows("SELECT id, name FROM tag WHERE user_id = :me"):
        if t["id"] != id_ and fold(t["name"]) == fold(name):
            raise Problem(f"you already have #{t['name']}.")
    me.update("tag", id_, name=name, color=color if color in COLORS else "ice")
    _reindex(me, "SELECT tx_id FROM tx_tag WHERE tag_id = :c", id_)


def delete_tag(me: Scope, id_: int) -> None:
    was = [r[0] for r in me.rows("SELECT t.id FROM tx t JOIN tx_tag g ON g.tx_id = t.id WHERE t.user_id = :me AND g.tag_id = :c", {"c": id_})]
    me.delete("tag", id_)
    from .transactions import reindex
    for t in was:
        reindex(me, t)
