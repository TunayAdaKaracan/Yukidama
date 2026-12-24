"""Template rendering helpers shared by the routers."""
import hashlib
import json
import re
import secrets
import time
from datetime import date, datetime, timezone
from urllib.parse import quote, unquote, urlparse

from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context

from . import money
from .categories import list_tags
from .config import ROOT_DIR, get_settings
from .strings import t

templates = Jinja2Templates(directory=str(ROOT_DIR / "templates"))
FLASH = "yd_flash"
_asset_cache = (0.0, "")


def asset_version() -> str:
    """A stamp that changes whenever any CSS/JS file does (for ?v=). Worked out at most every 2 seconds."""
    global _asset_cache
    now = time.monotonic()
    if now - _asset_cache[0] < 2 and _asset_cache[1]:
        return _asset_cache[1]
    files = sorted((ROOT_DIR / "static").glob("css/*.css")) + sorted((ROOT_DIR / "static").glob("js/*.js"))
    stamp = "|".join(f"{f.name}:{f.stat().st_mtime_ns}" for f in files)
    _asset_cache = (now, hashlib.sha1(stamp.encode()).hexdigest()[:8])
    return _asset_cache[1]


# ---------------------------------------------------------------- dates
def _parse(ts: str | None) -> datetime | None:
    try:
        return datetime.strptime((ts or "")[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def nice_datetime(ts: str | None) -> str:
    d = _parse(ts)
    if not d:
        return ""
    d = d.astimezone(get_settings().tz)
    return f"{d.day} {d:%b %Y} · {d:%H:%M}".lower()


def ago(ts: str | None) -> str:
    d = _parse(ts)
    if not d:
        return "never"
    sec = (datetime.now(timezone.utc) - d).total_seconds()
    for limit, div, unit in ((60, 1, ""), (3600, 60, "min"), (86400, 3600, "h"), (86400 * 30, 86400, "d")):
        if sec < limit:
            return f"{int(sec // div)} {unit} ago" if unit else "just now"
    return nice_datetime(ts).split(" · ")[0]


@pass_context
def day(ctx, value, year: bool = False) -> str:
    """'today', 'tomorrow', 'fri 5 mar'. Takes a date or 'YYYY-MM-DD'."""
    d = date.fromisoformat(value) if isinstance(value, str) else value
    if d is None:
        return ""
    me = ctx.get("me")
    today = me.today if me else date.today()
    near = {0: "today", 1: "tomorrow", -1: "yesterday"}.get((d - today).days)
    if near and not year:
        return near
    text = f"{d:%a} {d.day} {d:%b}".lower() if not year else f"{d.day} {d:%b}".lower()
    return text if d.year == today.year and not year else f"{text} {d.year}"


# ---------------------------------------------------------------- money (wrapped, so "hide amounts" can cover it)
@pass_context
def amount(ctx, value: int, sign: bool = False, currency: str | None = None):
    from markupsafe import Markup, escape
    me = ctx["me"]
    text = me.show(value, sign, currency)
    return Markup('<span class="amt"><span>{}</span></span>').format(escape(text))


@pass_context
def typed(ctx, value: int | None, currency: str | None = None) -> str:
    """An amount the way it goes into an input box."""
    me = ctx["me"]
    return "" if value is None else money.plain(value, currency or me.currency, me.fmt, group=False).replace("−", "-")


@pass_context
def short(ctx, value: int):
    """An amount on a chart's axis: whole numbers, 10k from ten thousand on."""
    from markupsafe import Markup
    me = ctx["me"]
    whole = value / 10 ** money.decimals(me.currency)
    big = abs(whole) >= 10_000
    text = f"{whole / 1000:,.1f}".removesuffix(".0") + "k" if big else f"{whole:,.0f}"
    if me.fmt == "eu":
        text = text.translate(str.maketrans(",.", ".,"))
    return Markup('<span class="amt"><span>{}</span></span>').format(text.replace("-", "−"))


@pass_context
def veil(ctx, text: str):
    """A sentence with amounts in it: each one gets the wrapper that lets "hide amounts" cover it."""
    from markupsafe import Markup, escape
    sym = re.escape(str(escape(money.symbol(ctx["me"].currency))))
    return Markup(re.sub(rf"[−+-]?(?:\d[\d.,]*\s?{sym}|{sym}\s?\d[\d.,]*\d|{sym}\s?\d)", r'<span class="amt"><span>\g<0></span></span>', str(escape(text))))


# ---------------------------------------------------------------- rows for the tables and bars under charts
def tab(rows: list[dict], *keys: str) -> list[list]:
    return [[r["p"].name, *(r[k] for k in keys)] for r in rows]


def running_tab(run: dict) -> list[list]:
    get = lambda xs, i: xs[i] if i < len(xs) else ""
    return [[str(i + 1), get(run["this"], i), *([run["last"][i]] if run["last"] else []), *([run["usual"][i]] if run["usual"] else [])] for i in range(run["days"])]


def linked(items: list[dict], where: str, key: str) -> list[dict]:
    return [{**x, "url": f"/transactions?{where}&{key}={quote(x['name']) if key == 'q' else x['id']}", "extra": f"{x['n']}×"} for x in items]


def cat_bars(cats: list[dict], where: str) -> list[dict]:
    return [{"name": c["cat"]["name"] if c["cat"] else "no category yet", "amount": c["amount"], "extra": f"{c['share']:.0f}%",
             "url": f"/transactions?{where}&kind=expense&" + (f"category={c['cat']['id']}" if c["cat"] else "none=1")} for c in cats if c["amount"] > 0]


templates.env.filters.update(zip=lambda a, b: list(zip(a, b)), nice_datetime=nice_datetime, ago=ago, day=day, money=amount, typed=typed, short=short, veil=veil)
templates.env.globals.update(tab=tab, running_tab=running_tab, linked=linked, cat_bars=cat_bars, col_tab=lambda c: [[r["long"], *r["values"]] for r in c["cols"]],
                             t=t, symbol=money.symbol, tag_data=lambda me: [{"name": g["name"], "color": g["color"], "n": g["n"]} for g in list_tags(me)])


# ---------------------------------------------------------------- answers
def local(url: str | None, fallback: str = "/") -> str:
    """Only addresses on this site: anything else becomes the fallback."""
    url = url or ""
    ok = url.startswith("/") and not url.startswith("//") and "\\" not in url and not any(ord(c) < 32 for c in url)
    return url if ok else fallback


def back(request: Request, fallback: str = "/") -> str:
    """The page a form was sent from."""
    r = urlparse(request.headers.get("referer") or "")
    return local(r.path + (f"?{r.query}" if r.query else ""), fallback)


def redirect(url: str, flash: str | None = None, undo: str | None = None):
    """A 303 to `url`; `flash` shows as a toast on the next page, with an undo button when `undo` is an address to post to."""
    resp = RedirectResponse(url, status_code=303)
    if flash:
        resp.set_cookie(FLASH, quote(json.dumps({"text": flash[:300], "undo": undo or ""})), max_age=60, httponly=True, samesite="lax", path="/")
    return resp


def _flash(request: Request) -> dict:
    try:
        got = json.loads(unquote(request.cookies.get(FLASH, "")))
        return {"text": str(got["text"]), "undo": local(got.get("undo"), "")}
    except (ValueError, KeyError, TypeError):
        return {}


def csp(nonce: str) -> str:
    """Pages may only run our own scripts (plus the one inline script that carries this page's nonce)."""
    return (f"default-src 'self'; script-src 'self' 'nonce-{nonce}'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


def render(request: Request, template: str, ctx: dict | None = None, status_code: int = 200):
    nonce = secrets.token_urlsafe(16)
    user = getattr(request.state, "user", None)
    dialog = request.headers.get("x-dialog") == "1"  # opened in a little window: only the form, no page around it
    flash = {} if dialog else _flash(request)
    base = {"flash": flash, "user": user, "csrf": user.csrf if user else "", "settings": get_settings(), "me": None, "dialog": dialog,
            "layout": "dialog.html" if dialog else "base.html", "ASSET_VERSION": asset_version(), "csp_nonce": nonce}
    if user and not dialog:
        me = (ctx or {}).get("me")
        base["bell"] = me.value("SELECT count(*) FROM notification WHERE user_id = :me AND seen_at IS NULL AND cleared_at IS NULL") if me else 0
    resp = templates.TemplateResponse(request, template, {**base, **(ctx or {})}, status_code=status_code)
    if flash:
        resp.delete_cookie(FLASH, path="/")
    resp.headers.setdefault("Content-Security-Policy", csp(nonce))
    return resp
