"""Admin → site settings. Saved values live in the `setting` table ('cfg.<field>' = JSON) and sit between the environment
and config.yml. Saving clears the settings cache, so the next request already uses them. (The registration switch has its
own page: registration.py.)"""
import json
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from .config import DB_PREFIX, env_names, get_settings, load_db_overrides
from .errors import Problem
from .money import CURRENCIES


@dataclass
class Field:
    name: str
    label: str
    help: str = ""
    kind: str = "text"  # text | url | bool | int | choice | tz
    choices: list = field(default_factory=list)
    min: int = 0
    max: int = 0


SECTIONS = [
    ("the site", "sparkle", [
        Field("title", "site name", "shown in the header and the browser tab."),
        Field("tagline", "tagline", "the little line under the name."),
        Field("base_url", "public address", "your real https:// address, without a slash at the end. Invite links use it.", "url"),
        Field("max_accounts", "most accounts", "nobody can sign up once there are this many. 0 = no limit. You can still add people yourself.", "int", max=100_000),
        Field("secure_cookies", "HTTPS-only login cookies", "turn on when the site is served over https (it should be).", "bool"),
        Field("paw_cursor", "paw mouse cursor", "the default; anyone can switch it by typing “paw”.", "bool"),
        Field("repository", "source code", "where the code of this copy is; the footer links to it. Running a fork or a changed copy? Put your own repository here.", "url")]),
    ("new people start with", "user", [
        Field("default_currency", "currency", "", "choice", [(c, f"{c} ({s})") for c, (s, _) in CURRENCIES.items()]),
        Field("default_number_format", "numbers", "", "choice", [("eu", "1.234,56"), ("us", "1,234.56")]),
        Field("timezone", "time zone", "like Europe/Rome. Also used for times on the admin pages.", "tz")]),
    ("keeping things", "archive", [
        Field("trash_days", "empty the trash after (days)", "", "int", min=1, max=3650),
        Field("backup_auto", "daily database backup", "a snapshot is saved on the server once a day.", "bool"),
        Field("backup_keep", "backups to keep", "older ones are removed.", "int", min=1, max=365)]),
    ("the outside world", "globe", [
        Field("rates_auto", "look up exchange rates", "from the European Central Bank, once a day, only when someone uses a second currency.", "bool"),
        Field("mcp", "AI apps may connect (MCP)", "at /mcp, only with an API key someone made for it. What the AI reads goes to whoever runs it; with one on your own computer it stays there.", "bool"),
        Field("notify_ntfy_servers", "ntfy servers people may use", "with commas between. Reminders only ever go to these and to the browsers' own push services.")]),
    ("easter eggs", "paw", [
        Field("egg_mascot", "click Kutup for a hop and a line", "", "bool"),
        Field("egg_konami", "konami code makes it snow", "", "bool"),
        Field("egg_console", "a hello in the browser console", "", "bool"),
        Field("egg_night_owl", "night owl Kutup (00:00–05:00)", "", "bool")])]
FIELDS = {f.name: f for _, _, fields in SECTIONS for f in fields}


def view() -> list[dict]:
    s, env, saved = get_settings(), env_names(), load_db_overrides()
    return [{"title": title, "icon": icon, "rows": [{"f": f, "value": getattr(s, f.name), "locked": f.name in env, "saved": f.name in saved}
                                                    for f in fields]} for title, icon, fields in SECTIONS]


def _parse(f: Field, raw: str):
    text = (raw or "").strip()
    if f.kind == "bool":
        return text == "1"
    if f.kind == "int":
        if not text.isdigit() or not f.min <= int(text) <= f.max:
            raise Problem(f"“{f.label}” must be a number from {f.min} to {f.max}.")
        return int(text)
    if f.kind == "choice" and text not in dict(f.choices):
        raise Problem(f"“{f.label}”: pick one of the options.")
    if f.kind == "url":
        text = text.rstrip("/")
        if not text.startswith(("http://", "https://")):
            raise Problem(f"“{f.label}” must start with http:// or https://.")
    if f.kind == "tz":
        try:
            ZoneInfo(text)
        except Exception:
            raise Problem(f"“{text}” isn't a time zone I know. Try Europe/Rome.")
    if f.name == "title" and not text:
        raise Problem("the site needs a name.")
    return text[:300]


def save(conn, form) -> list[str]:
    """Call inside a transaction, then apply() once it's committed. Returns what changed."""
    s, env, changed = get_settings(), env_names(), []
    for name, f in FIELDS.items():
        values = form.getlist(name)  # a switch sends a hidden "0" first, so the last one counts; missing = not on this form
        if name in env or not values:
            continue
        value = _parse(f, values[-1])
        if value != getattr(s, name):
            conn.execute("INSERT INTO setting(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                         (DB_PREFIX + name, json.dumps(value)))
            changed.append(name)
    return changed


def apply() -> None:
    get_settings.cache_clear()
