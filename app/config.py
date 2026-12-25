"""Settings. Priority: environment variables / .env  >  the admin page (saved in the database)  >  config/config.yml
>  defaults below. Saving on the admin page clears the cache (get_settings.cache_clear()), so changes apply at once."""
import json
import logging
import os
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import field_validator
from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent
log = logging.getLogger("kutup")

# config.yml section -> prefix added to each key to get the Settings field name
YAML_SECTIONS = {"server": "", "site": "", "storage": "", "defaults": "default_", "trash": "trash_", "rates": "rates_", "notify": "notify_",
                 "backups": "backup_", "eggs": "egg_"}


def config_file() -> Path:
    return Path(os.environ.get("CONFIG_FILE") or ROOT_DIR / "config" / "config.yml")


def load_yaml_config(path: Path) -> dict[str, Any]:
    """Read config.yml and flatten its sections into Settings field names (backups.keep -> backup_keep)."""
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must contain sections like 'server:' and 'site:'")
    out: dict[str, Any] = {}
    for section, values in raw.items():
        if section not in YAML_SECTIONS or not isinstance(values, dict):
            log.warning("config.yml: unknown section %r ignored", section)
            continue
        for key, value in values.items():
            name = YAML_SECTIONS[section] + key
            if name not in Settings.model_fields:
                log.warning("config.yml: unknown setting %s.%s ignored", section, key)
            elif value is not None:
                out[name] = value
    return out


# never editable on the admin page: how the server binds, where data lives, secrets, and what gets loaded at the start
NOT_EDITABLE = {"host", "port", "trusted_proxies", "data_dir", "secret_key", "owner_username", "owner_password", "mcp"}
DB_PREFIX = "cfg."


def env_names() -> set[str]:
    """Names set in the environment or .env (lowercase): these win over everything and can't be changed in admin."""
    names = {k.lower() for k in os.environ}
    try:
        from dotenv import dotenv_values
        if (ROOT_DIR / ".env").exists():
            names |= {k.lower() for k in dotenv_values(ROOT_DIR / ".env")}
    except Exception:
        pass
    return names


def _data_dir_guess() -> Path:
    """Where app.db is, before Settings exists: DATA_DIR from the environment / .env, else config.yml, else data/."""
    raw = os.environ.get("DATA_DIR")
    if not raw:
        try:
            from dotenv import dotenv_values
            raw = dotenv_values(ROOT_DIR / ".env").get("DATA_DIR") if (ROOT_DIR / ".env").exists() else None
        except Exception:
            raw = None
    if not raw:
        try:
            raw = load_yaml_config(config_file()).get("data_dir")
        except Exception:
            raw = None
    path = Path(raw) if raw else ROOT_DIR / "data"
    return path if path.is_absolute() else ROOT_DIR / path


def load_db_overrides() -> dict[str, Any]:
    """Values saved on the admin page (setting rows 'cfg.<field>' = JSON)."""
    db = _data_dir_guess() / "app.db"
    if not db.exists():
        return {}
    try:
        conn = sqlite3.connect(db, timeout=5)
        try:
            rows = conn.execute("SELECT key, value FROM setting WHERE key LIKE 'cfg.%'").fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return {}  # first boot: no table yet
    out = {}
    for key, value in rows:
        name = key[len(DB_PREFIX):]
        if name in Settings.model_fields and name not in NOT_EDITABLE:
            try:
                out[name] = json.loads(value)
            except ValueError:
                pass
    return out


class _Source(PydanticBaseSettingsSource):
    load = staticmethod(lambda: {})

    def get_field_value(self, field: FieldInfo, field_name: str):  # required by the base class, unused
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        return self.load()


class YamlSource(_Source):
    load = staticmethod(lambda: load_yaml_config(config_file()))


class DbSource(_Source):
    load = staticmethod(load_db_overrides)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- server
    host: str = "0.0.0.0"
    port: int = 8000
    # who may set X-Forwarded-For: this machine and private networks (a proxy in Docker / on the LAN)
    trusted_proxies: str = "127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7"

    # --- site
    base_url: str = "http://localhost:8000"
    title: str = "Yukidama"
    tagline: str = "a cozy winter pantry for your money"
    registration: str = "closed"  # closed | invite | open
    max_accounts: int = 0         # 0 = no limit (only counts for people signing up themselves)
    timezone: str = "Europe/Rome"
    secure_cookies: bool = False
    paw_cursor: bool = True
    # where this copy's source code is: the footer links to it. Running a changed copy? Point it at your own repository.
    repository: str = "https://github.com/TunayAdaKaracan/yukidama"

    mcp: bool = False  # MCP=true in .env: let AI apps connect at /mcp, with an API key. Needs a restart

    # --- defaults for new people
    default_currency: str = "EUR"
    default_number_format: str = "eu"  # eu = 1.234,56 · us = 1,234.56

    trash_days: int = 30
    rates_auto: bool = True             # look up exchange rates (only when someone has a second currency)
    notify_ntfy_servers: str = "https://ntfy.sh"  # where reminders may be sent, with commas between
    backup_auto: bool = True
    backup_keep: int = 7

    # --- easter eggs
    egg_mascot: bool = True
    egg_konami: bool = True
    egg_console: bool = True
    egg_night_owl: bool = True

    data_dir: Path = ROOT_DIR / "data"

    # --- secrets: .env / environment only
    secret_key: str = "dev-secret-change-me"
    owner_username: str = "kutup"
    owner_password: str = "changeme"

    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings):
        return init_settings, env_settings, dotenv_settings, DbSource(settings_cls), YamlSource(settings_cls), file_secret_settings

    @field_validator("data_dir")
    @classmethod
    def _relative_to_project(cls, v: Path) -> Path:
        return v if v.is_absolute() else ROOT_DIR / v

    @field_validator("registration")
    @classmethod
    def _registration(cls, v: str) -> str:
        return v if v in ("closed", "invite", "open") else "closed"

    @property
    def tz(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            return ZoneInfo("UTC")

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def public_base(self) -> str:
        return self.base_url.rstrip("/")

    @property
    def eggs(self) -> dict[str, bool]:
        return {name[4:]: getattr(self, name) for name in type(self).model_fields if name.startswith("egg_")}


# what .env.example and the defaults above say: anyone can look these up
KNOWN_SECRET_KEYS = {"", "dev-secret-change-me", "change-me"}
KNOWN_PASSWORDS = {"", "changeme", "change-me-to-something-long"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
