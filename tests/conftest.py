import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

_tmp = os.environ.get("YUKIDAMA_TEST_DIR") or tempfile.mkdtemp(prefix="yukidama-test-")
os.environ["YUKIDAMA_TEST_DIR"] = _tmp
os.environ.update(DATA_DIR=_tmp, OWNER_USERNAME="kutup", OWNER_PASSWORD="pw-kutup", SECRET_KEY="test-secret", CONFIG_FILE=str(Path(_tmp) / "none.yml"), MCP="true")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app import auth, people, wallets  # noqa: E402
from app import scope as scope_module  # noqa: E402
from app.db import connect  # noqa: E402
from app.main import app  # noqa: E402

app_client = TestClient(app)
_n = 0


@pytest.fixture(scope="session", autouse=True)
def running():
    with app_client:  # runs the startup: database, owner account, jobs
        yield


@pytest.fixture(autouse=True)
def calm():
    """No test should be slowed down by another one's login attempts."""
    auth._failures.clear()


@pytest.fixture
def conn():
    c = connect()
    yield c
    c.close()


def new_user(conn, role="user", **prefs) -> tuple[int, str]:
    global _n
    _n += 1
    name = f"fox{_n}"
    uid = people.create_user(conn, name, "snowy-paws", role=role)
    people.set_prefs(conn, SimpleNamespace(id=uid, prefs={}), onboarded=True, **prefs)
    return uid, name


class Browser(TestClient):
    """Someone logged in; posts carry the CSRF token by themselves."""

    def __init__(self, name, password="snowy-paws"):
        super().__init__(app, follow_redirects=False)
        r = self.post("/login", data={"username": name, "password": password})
        assert r.status_code == 303, r.text
        self.csrf = re.search(r'data-csrf="([^"]+)"', self.get("/settings").text).group(1)

    def act(self, url, _dialog=False, **data):
        return self.post(url, data={"csrf": self.csrf, **data}, headers={"X-Dialog": "1"} if _dialog else {})


@pytest.fixture
def today(monkeypatch):
    """Set the day everyone thinks it is: today("2026-03-15")."""
    def set_(text):
        monkeypatch.setattr(scope_module.Scope, "today", property(lambda self: date.fromisoformat(text)))
    return set_


@pytest.fixture
def me(conn, today):
    """A person with a bank account of 1.000 € from the start of 2026, on 15 March 2026."""
    today("2026-03-15")
    uid, _ = new_user(conn)
    return with_bank(conn, uid)


def with_bank(conn, uid, **prefs):
    import json
    p = json.loads(conn.execute("SELECT prefs_json FROM user WHERE id = ?", (uid,)).fetchone()[0])
    m = scope_module.Scope(conn, SimpleNamespace(id=uid, prefs={**p, **prefs}))
    m.bank = wallets.create(m, {"name": "bank", "kind": "bank", "opening_balance": "1000", "opening_date": "2026-01-01", "is_everyday": "1", "in_net_worth": "1"})
    return m


def account(me, name, kind, amount="0", everyday="0"):
    return wallets.create(me, {"name": name, "kind": kind, "opening_balance": amount, "opening_date": "2026-01-01", "is_everyday": everyday, "in_net_worth": "1"})


def spend(me, amount, day="2026-03-10", category=None, account=None, **more):
    from app import transactions
    return transactions.save(me, {"kind": "expense", "amount": amount, "date": day, "account_id": account or me.bank, "category_id": category, **more})
