"""Browser notifications (Web Push): the encryption checked against the example in RFC 8291 itself, the signature checked
with the public key, and nothing sent anywhere but the browsers' own push services."""
import json

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from app import webpush as P
from app.errors import Problem

# RFC 8291, section 5 and appendix A
PLAIN = b"When I grow up, I want to be a watermelon"
AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
AS_PUBLIC = "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"
UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
SALT = "DGv6ra1nlYgDCS1FRnbzlw"
HEADER = "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"
CIPHER = "8pfeW0KbunFT06SuDKoJH9Ql87S1QUrdirN6GcG7sFz1y1sqLgVi1VhjVkHsUoEsbI_0LpXMuGvnzQ"
CHROME = "https://fcm.googleapis.com/fcm/send/abc:def"


def sub(endpoint=CHROME, **keys):
    return {"endpoint": endpoint, "keys": {"p256dh": UA_PUBLIC, "auth": AUTH, **keys}}


def test_the_encryption_is_the_one_in_the_rfc():
    sender = ec.derive_private_key(int.from_bytes(P.unb64(AS_PRIVATE), "big"), ec.SECP256R1())
    assert P.b64(P._point(sender.public_key())) == AS_PUBLIC
    body = P.encrypt(PLAIN, P.unb64(UA_PUBLIC), P.unb64(AUTH), salt=P.unb64(SALT), sender=sender)
    assert len(body) == 86 + len(P.unb64(CIPHER))
    assert P.b64(body[:86]) == HEADER and P.b64(body[86:]) == CIPHER


def test_every_message_is_new():
    a, b = (P.encrypt(PLAIN, P.unb64(UA_PUBLIC), P.unb64(AUTH)) for _ in range(2))
    assert a[:16] != b[:16] and a[21:86] != b[21:86]  # its own salt and its own key each time


def test_the_signature_is_checked_by_the_public_key(conn):
    key = P.server_key(conn)
    assert P.server_key(conn).private_numbers() == key.private_numbers()  # made once, then kept
    head = P.vapid(key, CHROME, now=1_000_000)
    t, k = head.removeprefix("vapid t=").split(", k=")
    assert k == P.public_key(conn)
    a, b, sig = t.split(".")
    claims = json.loads(P.unb64(b))
    assert json.loads(P.unb64(a)) == {"typ": "JWT", "alg": "ES256"} and claims["aud"] == "https://fcm.googleapis.com" and claims["exp"] == 1_000_000 + 12 * 3600
    raw = P.unb64(sig)
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), P.unb64(k))
    public.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")), f"{a}.{b}".encode(), ec.ECDSA(hashes.SHA256()))


@pytest.mark.parametrize("endpoint", ["https://updates.push.services.mozilla.com/wpush/v2/x", "https://wns2-par02p.notify.windows.com/w/?token=x",
                                      "https://web.push.apple.com/QGx", CHROME])
def test_the_push_services_of_the_browsers(endpoint):
    assert P.checked(sub(endpoint))["endpoint"] == endpoint


@pytest.mark.parametrize("bad", [sub("http://fcm.googleapis.com/fcm/send/x"), sub("https://fcm.googleapis.com.evil.example/x"), sub("https://evil.example/fcm.googleapis.com"),
                                 sub("https://user@fcm.googleapis.com/x"), sub("https://fcm.googleapis.com:8443/x"), sub("https://fcm.googleapis.com:x/x"),
                                 sub("https://169.254.169.254/"), sub("https://localhost/x"), sub(p256dh="AAAA"), sub(auth="AAAA"), {"endpoint": CHROME}, "not json", None])
def test_nothing_else(bad):
    with pytest.raises(Problem):
        P.checked(bad)


def test_sending(conn, monkeypatch):
    got = []
    monkeypatch.setattr(P, "_push", lambda url, body, headers: got.append((url, body, headers)))
    P.send(conn, sub(), {"title": "Yukidama", "body": "rent is due tomorrow " * 300, "url": "/bell"})
    url, body, headers = got[0]
    assert url == CHROME and headers["Content-Encoding"] == "aes128gcm" and headers["Authorization"].startswith("vapid t=") and len(body) < 4096
    import urllib.error
    monkeypatch.setattr(P, "_push", lambda *a: (_ for _ in ()).throw(urllib.error.HTTPError(CHROME, 410, "gone", {}, None)))
    with pytest.raises(P.Gone):
        P.send(conn, sub(), {"title": "x", "body": "y"})


# ---------------------------------------------------------------- in the daily message, and on the page
from datetime import datetime  # noqa: E402

from app import notify, secretbox  # noqa: E402
from app import schedules as S  # noqa: E402

from .conftest import Browser, new_user, with_bank  # noqa: E402


@pytest.fixture
def pushed(monkeypatch):
    out = []
    monkeypatch.setattr(P, "_push", lambda url, body, headers: out.append(url))
    return out


def due(me):
    S.create(me, {"kind": "bill", "name": "rent", "amount": "700", "unit": "month", "next_date": "2026-03-17", "account_id": me.bank})
    S.sync(me)
    notify.collect(me)


def test_the_daily_message_reaches_the_browsers(me, pushed, monkeypatch):
    due(me)
    when = datetime.fromisoformat("2026-03-15 09:10").replace(tzinfo=me.tz)
    assert not notify.deliver(me, when)  # nowhere to send yet
    notify.add_device(me, sub(), "Mozilla/5.0 (Windows NT 10.0) Chrome/140.0 Safari/537.36")
    notify.add_device(me, sub(CHROME + "2"), "Mozilla/5.0 (Linux; Android 15) Chrome/140.0 Mobile Safari/537.36")
    assert [d["name"] for d in notify.devices(me)] == ["Chrome on Windows", "Chrome on Android"]
    row = me.conn.execute("SELECT sealed, endpoint_hash FROM push_device WHERE user_id = ? ORDER BY id", (me.uid,)).fetchone()
    assert "fcm" not in row[0] and "fcm" not in row[1] and secretbox.unseal(row[0])["endpoint"] == CHROME  # stored locked
    assert notify.deliver(me, when) and pushed == [CHROME, CHROME + "2"]
    assert not notify.deliver(me, when)  # once a day


def test_a_browser_that_says_no_more_goes_off_the_list(me, monkeypatch):
    import urllib.error
    due(me)
    notify.add_device(me, sub(), "Firefox/140.0")
    notify.add_device(me, sub(CHROME + "2"), "Firefox/140.0")
    def answer(url, body, headers):
        raise urllib.error.HTTPError(url, 410 if url == CHROME else 500, "x", {}, None)
    monkeypatch.setattr(P, "_push", answer)
    got = notify.send_test(me)
    assert set(got) == {"Firefox", "Firefox (2)"} and "off the list" in got["Firefox"] and "(500)" in got["Firefox (2)"]
    assert [d["last_error"] for d in notify.devices(me)] == ["its push service answered with an error (500)."]


def test_one_browser_belongs_to_one_person(conn, pushed):
    ua, _ = new_user(conn)
    ub, _ = new_user(conn)
    a, b = with_bank(conn, ua), with_bank(conn, ub)
    notify.add_device(a, sub(), "")
    notify.add_device(b, sub(), "")  # the same browser, someone else logged in now
    assert not notify.devices(a) and len(notify.devices(b)) == 1
    notify.remove_device(a, endpoint=CHROME)  # a can't take it back off b
    assert len(notify.devices(b)) == 1
    for n in range(P.MOST - 1):
        notify.add_device(b, sub(f"{CHROME}{n}"), "")
    with pytest.raises(Problem, match="enough"):
        notify.add_device(b, sub(CHROME + "x"), "")
    notify.add_device(b, sub(), "")  # the same one again is fine
    notify.remove_device(b, endpoint=CHROME)
    assert len(notify.devices(b)) == P.MOST - 1


def test_a_new_secret_key_makes_a_new_server_key(conn, monkeypatch):
    from app import config
    ua, _ = new_user(conn)
    a = with_bank(conn, ua)
    notify.add_device(a, sub(), "")
    first = P.public_key(conn)
    assert P.public_key(conn) == first
    monkeypatch.setattr(config.get_settings(), "secret_key", "another one entirely")
    assert P.public_key(conn) != first and not notify.devices(a)  # the browsers have to say yes again


def test_the_page(conn, pushed):
    uid, name = new_user(conn)
    with_bank(conn, uid)
    a = Browser(name)
    page = a.get("/settings/reminders").text
    key = conn.execute("SELECT value FROM setting WHERE key = 'push_key'").fetchone()[0]
    assert "data-push" in page and f'data-key="{P.public_key(conn)}"' in page and key not in page and "Discord" not in page
    assert a.post("/settings/reminders/browser", data={"subscription": json.dumps(sub())}).status_code == 400  # no CSRF
    assert not conn.execute("SELECT count(*) FROM push_device").fetchone()[0]
    assert "only sends to" in a.act("/settings/reminders/browser", _dialog=True, subscription=json.dumps(sub("https://evil.example/x"))).json()["error"]
    assert a.act("/settings/reminders/browser", subscription=json.dumps(sub()), _dialog=False).status_code == 303
    page = a.get("/settings/reminders").text
    assert "a browser" in page and CHROME not in page and "send a test" in page
    a.act("/settings/reminders/test")
    assert pushed == [CHROME]
    a.act("/settings/reminders/browser", off="1", endpoint=CHROME)
    assert "a browser" not in a.get("/settings/reminders").text.split('id="browser"')[1].split("</section>")[0]
