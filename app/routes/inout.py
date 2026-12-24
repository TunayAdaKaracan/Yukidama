"""In and out: bank files, exports, receipts, rules, exchange rates and API keys."""
import tempfile

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask

from .. import apikeys, exporter, importer, rates, receipts, rules
from .. import categories as C
from .. import transactions as T
from .. import wallets as W
from ..auth import get_me, post_me
from ..config import get_settings
from ..db import tx
from ..errors import Problem
from ..money import CURRENCIES, decimals
from ..web import redirect, render
from .transactions import me_typed

router = APIRouter()


# ---------------------------------------------------------------- bank files
@router.get("/import")
def import_page(request: Request, me=Depends(get_me)):
    return render(request, "import.html", {"me": me, "accounts": W.list_accounts(me), "past": importer.list_imports(me)})


@router.post("/import")
def import_start(request: Request, me=Depends(post_me)):
    f = me.form.get("file")
    raw = f.file.read(6_000_000) if hasattr(f, "file") else b""
    with tx(me.conn):
        id_ = importer.start(me, me.form.get("account_id"), getattr(f, "filename", ""), raw)
    return redirect(f"/import/{id_}")


@router.get("/import/{id_}")
def import_check(id_: int, request: Request, me=Depends(get_me)):
    b, data, m = importer.draft(me, id_)
    acc = me.one("account", b["account_id"])
    rows, error = [], ""
    try:
        rows = importer.plan(me, acc["id"], importer.rows_of(data, m, decimals(acc["currency"])), importer.edits_of(b))
    except Problem as e:
        error = str(e)
    names = data[0] if m["header"] else [f"column {i + 1}" for i in range(len(data[0]))]
    count = {s: sum(r["state"] == s for r in rows) for s in ("new", "tick", "maybe", "here", "bad")}
    count["on"], count["edited"] = sum(bool(r.get("on")) for r in rows), sum(bool(r.get("edited")) for r in rows)
    groups = importer.name_groups(rows, importer.edits_of(b)["names"])
    offers = importer.repeat_offers(me, rows, importer.edits_of(b)) if rows else []
    return render(request, "import_check.html", {"me": me, "b": b, "acc": acc, "m": m, "columns": [(i, n or f"column {i + 1}", next((r[i] for r in data[1:] if r[i]), "")[:30]) for i, n in enumerate(names)],
                                                 "rows": rows, "error": error, "count": count, "cats": importer.category_names(me), "orders": importer.DATE_ORDERS,
                                                 "groups": groups, "offers": offers, "expense": C.list_categories(me, "expense"), "income": C.list_categories(me, "income")})


def _row_page(request, me, id_, line, status=200, error="", v=None):
    b, acc, rows, r = importer.row_of(me, id_, line)
    same = sum(1 for x in rows if x is not r and x.get("kind") == r["kind"] and x["state"] != "here" and importer.fold(x["name"]) == importer.fold(r["name"]))
    use = "occ:%s" % r["occ"] if r.get("occ") else "to:%s" % r["other"]["other_account_id"] if r["other"] else "new"
    v = v or {"name": r["name"], "category_id": r["category_id"], "use": use, "all": bool(r.get("by_name")), "rule": bool(importer.edits_of(b)["names"].get(importer.name_key(r["kind"], r["name"]), {}).get("rule"))}
    return render(request, "import_row.html", {"me": me, "b": b, "acc": acc, "r": r, "v": v, "same": same, "error": error,
                                               "payments": importer.payments_for(me, acc, rows, r), "categories": C.list_categories(me, r["kind"]),
                                               "plans": importer.plans_for(me, W.family(me, acc["id"]), r), "typed": me_typed(me, abs(r["amount"]), acc["currency"]),
                                               "accounts": [a for a in W.list_accounts(me) if a["id"] not in W.family(me, acc["id"])]}, status)


@router.get("/import/{id_}/row/{line}")
def import_row(id_: int, line: int, request: Request, me=Depends(get_me)):
    return _row_page(request, me, id_, line)


@router.post("/import/{id_}/row/{line}")
def import_row_save(id_: int, line: int, request: Request, me=Depends(post_me)):
    try:
        with tx(me.conn):
            if me.form.get("forget") == "1":
                importer.forget_row(me, id_, line)
            else:
                importer.edit_row(me, id_, line, me.form)
    except Problem as e:
        return _row_page(request, me, id_, line, 422, str(e), dict(me.form))
    return redirect(f"/import/{id_}")


@router.post("/import/{id_}/row/{line}/pick")
def import_row_pick(id_: int, line: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        importer.pick_row(me, id_, line, me.form.get("on") == "1")
    return Response(status_code=204)


@router.post("/import/{id_}/names")
def import_names(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        n, gone = importer.edit_names(me, id_, me.form)
    said = [f"{n} {'name' if n == 1 else 'names'} sorted ✧"] if n else []
    if gone:  # never quietly: say what couldn't be kept
        said.append(f"{gone} {'name is' if gone == 1 else 'names are'} no longer in the list, so {'its' if gone == 1 else 'their'} category wasn't changed. Have a look below.")
    return redirect(f"/import/{id_}", " ".join(said) or None)


@router.post("/import/{id_}/repeat")
def import_repeat(id_: int, request: Request, me=Depends(post_me)):
    try:
        with tx(me.conn):
            if me.form.get("no") == "1":
                name = importer.no_repeat(me, id_, me.form.get("key") or "")
                return redirect(f"/import/{id_}", f"“{name}” won't be asked about again.")
            got = importer.make_repeat(me, id_, me.form)
    except Problem as e:
        return redirect(f"/import/{id_}", str(e))
    what = {"subscription": "a subscription", "bill": "a bill", "income": "repeating income"}[got["kind"]]
    return redirect(f"/import/{id_}", f"“{got['name']}” is now {what}, and its {got['n']} rows here are its payments ✧")


@router.post("/import/{id_}/start-over")
def import_start_over(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        importer.start_over(me, id_)
    return redirect(f"/import/{id_}", "your changes to this file are gone.")


@router.post("/import/{id_}/columns")
def import_columns(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        importer.remap(me, id_, me.form)
    return redirect(f"/import/{id_}")


@router.post("/import/{id_}")
def import_do(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        got = importer.finish(me, id_, me.form.getlist("row"))
    extra = f", {got['ticked']} of them ticked off a payment" if got["ticked"] else ""
    return redirect("/import", f"{got['n']} added{extra} ✧", f"/import/{id_}/undo")


@router.post("/import/{id_}/undo")
def import_undo(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        n = importer.undo(me, id_)
    return redirect("/import", f"{n} moved to the trash.")


# ---------------------------------------------------------------- out
@router.get("/export/transactions.csv")
def export_csv(request: Request, me=Depends(get_me)):
    f = T.Filter.read(me, request.query_params)
    text = exporter.transactions_csv(me, f)
    return Response(text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="yukidama-{me.today}.csv"'})


@router.post("/export/all")
def export_all(request: Request, me=Depends(post_me)):
    out = tempfile.NamedTemporaryFile(prefix="yukidama-", suffix=".zip", dir=get_settings().data_dir, delete=False)
    with out:
        exporter.write_zip(me, out)
    from pathlib import Path
    return FileResponse(out.name, media_type="application/zip", filename=f"yukidama-{me.user.username}-{me.today}.zip", background=BackgroundTask(Path(out.name).unlink, missing_ok=True))


@router.post("/bring")
def bring(request: Request, me=Depends(post_me)):
    f = me.form.get("file")
    if not hasattr(f, "file") or not f.filename:
        raise Problem("pick the zip first.")
    try:
        with tx(me.conn):
            n = exporter.bring_in(me, f.file)
    except exporter.NoRate:  # look the rates up (not while holding the database) and try once more
        from .. import rates
        rates.refresh(me.conn, me.today)
        f.file.seek(0)
        with tx(me.conn):
            n = exporter.bring_in(me, f.file)
    return redirect("/", f"welcome back! {n} things are back ✧")


# ---------------------------------------------------------------- receipts
@router.get("/receipts/{id_}")
def receipt(id_: int, me=Depends(get_me)):
    p = receipts.path_of(me, id_)
    if not p.exists():
        from ..scope import Missing
        raise Missing()
    return FileResponse(p, media_type="image/webp", headers={"Cache-Control": "private, no-store", "Content-Disposition": "inline", "Content-Security-Policy": "default-src 'none'"})


@router.post("/receipts/{id_}/delete")
def receipt_delete(id_: int, request: Request, me=Depends(post_me)):
    t = me.one("receipt", id_)["tx_id"]
    with tx(me.conn):
        receipts.remove(me, id_)
    return redirect(f"/transactions/{t}" if t else "/transactions", "the photo is gone.")


# ---------------------------------------------------------------- rules
@router.get("/rules")
def rules_page(request: Request, me=Depends(get_me)):
    return render(request, "rules.html", {"me": me, "rules": rules.list_rules(me), "offers": rules.offers(me)})


def _rule_form(request, me, v: dict, status: int = 200, **ctx):
    cat = str(v.get("category_id") or "")
    hits = rules.would_change(me, v.get("text"), int(cat)) if cat.isdigit() and me.one("category", cat) else []
    return render(request, "rule_form.html", {"me": me, "v": v, "categories": C.list_categories(me), "accounts": W.list_accounts(me), "hits": hits, **ctx}, status)


@router.get("/rules/new")
def rule_new_page(request: Request, text: str = "", category: str = "", me=Depends(get_me)):
    return _rule_form(request, me, {"text": text[:80], "category_id": category if category.isdigit() else ""})


@router.get("/rules/{id_}")
def rule_page(id_: int, request: Request, me=Depends(get_me)):
    r = dict(me.one("rule", id_))
    return _rule_form(request, me, r, r=r)


def _rule_save(request, me, id_=None):
    f = me.form
    r = dict(me.one("rule", id_)) if id_ else None
    try:
        with tx(me.conn):
            new = rules.save(me, f, id_)
            n = rules.apply(me, new, f.getlist("apply"))
    except Problem as e:
        return _rule_form(request, me, {**dict(f), "id": id_}, 422, error=str(e), r=r)
    return redirect("/rules", f"saved, and {n} older one{'' if n == 1 else 's'} sorted ✧" if n else "saved ✧")


@router.post("/rules/new")
def rule_new(request: Request, me=Depends(post_me)):
    return _rule_save(request, me)


@router.post("/rules/{id_}")
def rule_edit(id_: int, request: Request, me=Depends(post_me)):
    return _rule_save(request, me, id_)


@router.post("/rules/{id_}/delete")
def rule_delete(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        me.delete("rule", id_)
    return redirect("/rules", "deleted. What it sorted stays sorted.")


# ---------------------------------------------------------------- rates and keys
@router.post("/settings/rate")
def rate(request: Request, me=Depends(post_me)):
    code = me.form.get("currency") or ""
    if code not in CURRENCIES or code == me.currency:
        raise Problem("pick one of the currencies.")
    with tx(me.conn):
        rates.set_mine(me, code, me.form.get("rate"))
        if rates.per_unit(me, code) is None:
            raise Problem(f"there's no official rate for {code} yet, so yours has to stay.")
        me.conn.execute("UPDATE user SET synced_on = NULL WHERE id = ?", (me.uid,))
    return redirect("/settings#currencies", "saved ✧")


@router.post("/settings/keys")
def key_new(request: Request, me=Depends(post_me)):
    f = me.form
    with tx(me.conn):
        key = apikeys.create(me, f.get("name"), f.get("read") == "1", f.get("write") == "1")
    return render(request, "key.html", {"me": me, "key": key, "write": f.get("write") == "1", "base": get_settings().public_base, "mcp": get_settings().mcp})


@router.post("/settings/keys/{id_}/delete")
def key_delete(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        me.delete("api_key", id_)
    return redirect("/settings#keys", "that key doesn't work any more.")


