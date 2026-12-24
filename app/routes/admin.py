"""Admin: people, the registration switch, invites, site settings, backups, the activity log. Nothing here shows money."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from .. import backups, registration, siteconfig
from .. import people as P
from ..auth import post_admin, require_admin
from ..config import get_settings
from ..db import get_db, tx
from ..errors import Problem
from ..web import redirect, render

router = APIRouter(prefix="/admin")
TABS = {"people": "user", "invites": "gift", "site": "gear", "backups": "archive", "activity": "history"}
OWNER_TABS = ("site", "backups")  # a backup holds everyone's money, so it's the owner's alone


def _owner(a) -> None:
    if a.user.role != "owner":
        raise HTTPException(404)


@router.get("")
def page(request: Request, tab: str = "people", user=Depends(require_admin), conn=Depends(get_db)):
    tabs = {k: v for k, v in TABS.items() if user.role == "owner" or k not in OWNER_TABS}
    tab = tab if tab in tabs else "people"
    reg = registration.state(conn)
    closes = None
    if reg.closes_at:
        closes = datetime.fromisoformat(reg.closes_at).replace(tzinfo=timezone.utc).astimezone(get_settings().tz).strftime("%Y-%m-%dT%H:%M")
    ctx = {"tab": tab, "tabs": tabs, "reg": reg, "closes": closes, "users": P.list_users(conn), "can_manage": lambda x: P.can_manage(user, x)}
    if tab == "invites":
        ctx.update(invites=P.list_invites(conn), base=get_settings().public_base)
    if tab == "site":
        ctx["config"] = siteconfig.view()
    if tab == "backups":
        ctx["snapshots"] = backups.listing()
    if tab == "activity":
        ctx["log"] = P.audit_entries(conn)
    return render(request, "admin.html", ctx)


# ---------------------------------------------------------------- the registration switch
@router.post("/registration")
def switch(request: Request, a=Depends(post_admin)):
    mode, f = a.form.get("mode"), a.form
    if mode not in registration.MODES:
        raise Problem("pick closed, invite or open.")
    if registration.state(a.conn).locked:
        raise Problem("REGISTRATION is set in .env, which wins over this switch. Remove it there first.")
    closes, places = None, None
    if mode != "closed" and f.get("closes_at"):
        try:
            at = datetime.fromisoformat(f["closes_at"]).replace(tzinfo=get_settings().tz)
        except ValueError:
            raise Problem("the closing time doesn't look right.")
        if at < datetime.now(timezone.utc) + timedelta(seconds=30):
            raise Problem("the closing time has already passed.")
        closes = at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    if mode != "closed" and (f.get("places") or "").strip():
        if not f["places"].strip().isdigit() or not 1 <= int(f["places"]) <= 10_000:
            raise Problem("new accounts: a number from 1 to 10000, or empty for no limit.")
        places = int(f["places"])
    with tx(a.conn):
        registration.switch(a.conn, mode, closes, places)
        P.audit(a.conn, a.user.id, "registration", mode=mode, closes_at=closes, places=places)
    siteconfig.apply()
    return redirect("/admin", {"closed": "registrations are closed.", "invite": "people with an invite can join now.", "open": "the door is open: anyone can join."}[mode])


# ---------------------------------------------------------------- people
@router.post("/people")
def create(request: Request, a=Depends(post_admin)):
    f = a.form
    role = f.get("role") or "user"
    if role != "user" and a.user.role != "owner":
        raise Problem("only the owner can make admins.")
    with tx(a.conn):
        P.create_user(a.conn, f.get("username"), f.get("password"), display_name=f.get("display_name") or "", role=role)
        P.audit(a.conn, a.user.id, "user.create", user=f.get("username"), role=role)
    return redirect("/admin", f"made “{f['username'].strip()}”. Give them the password yourself.")


@router.post("/people/{uid}/{action}")
def person(uid: int, action: str, request: Request, a=Depends(post_admin)):
    target = P.get_user(a.conn, uid)
    if action == "link":
        with tx(a.conn):
            token = P.create_reset(a.conn, a.user, uid)
        return render(request, "admin_link.html", {"target": target, "link": f"{get_settings().public_base}/reset/{token}", "hours": P.RESET_HOURS})
    if action == "delete" and (a.form.get("confirm") or "").strip() != target["username"]:
        raise Problem("type the username exactly to delete the account.")
    do = {"disable": lambda: P.set_disabled(a.conn, a.user, uid, True), "enable": lambda: P.set_disabled(a.conn, a.user, uid, False),
          "admin": lambda: P.set_role(a.conn, a.user, uid, "admin"), "user": lambda: P.set_role(a.conn, a.user, uid, "user"),
          "delete": lambda: P.delete_user(a.conn, a.user, uid)}.get(action)
    if not do:
        raise HTTPException(404)
    with tx(a.conn):
        do()
    return redirect("/admin", {"disable": "they can't log in any more.", "enable": "they can log in again.", "delete": "the account and everything in it is gone."}
                    .get(action, "saved ✧"))


# ---------------------------------------------------------------- invites
@router.post("/invites")
def invite(request: Request, a=Depends(post_admin)):
    f = a.form
    try:
        uses, days = int(f.get("uses") or 1), int(f["days"]) if f.get("days") else None
    except ValueError:
        raise Problem("those numbers don't look right.")
    with tx(a.conn):
        P.create_invite(a.conn, a.user, uses, days, f.get("note") or "")
    return redirect("/admin?tab=invites", "made an invite ✧ copy its link and send it.")


@router.post("/invites/delete")
def invite_delete(request: Request, a=Depends(post_admin)):
    with tx(a.conn):
        a.conn.execute("DELETE FROM invite WHERE code = ?", (a.form.get("code"),))
        P.audit(a.conn, a.user.id, "invite.delete")
    return redirect("/admin?tab=invites", "that invite doesn't work any more.")


# ---------------------------------------------------------------- the owner's corner
@router.post("/site")
def site(request: Request, a=Depends(post_admin)):
    _owner(a)
    with tx(a.conn):
        changed = siteconfig.save(a.conn, a.form)
        if changed:
            P.audit(a.conn, a.user.id, "settings.change", changed=changed)
    siteconfig.apply()
    return redirect("/admin?tab=site", "saved ✧ it already counts." if changed else "nothing changed.")


@router.post("/backups")
def backup_now(request: Request, a=Depends(post_admin)):
    _owner(a)
    backups.make()
    P.audit(a.conn, a.user.id, "backup.make")
    return redirect("/admin?tab=backups", "backed up ✧ download it to keep it somewhere safe.")


@router.get("/backups/{name}")
def backup_download(name: str, user=Depends(require_admin), conn=Depends(get_db)):
    path = backups.path_of(name) if user.role == "owner" else None
    if not path:
        raise HTTPException(404)
    P.audit(conn, user.id, "backup.download", name=name)
    return FileResponse(path, media_type="application/gzip", filename=name)
