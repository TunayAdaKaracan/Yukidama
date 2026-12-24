"""Notifications in the browser (Web Push), with nothing but `cryptography`.

A browser that says yes gives us its push address (at Google for Chrome, Mozilla for Firefox, Microsoft for Edge, Apple for
Safari) and two keys. Each message is encrypted for that one browser (RFC 8291, aes128gcm), so the push service carries it
without being able to read it, and signed with this server's own key (VAPID, RFC 8292), so nobody else can send to it.
This server only ever sends to those push services: an address anywhere else is refused."""
import base64
import json
import os
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import secretbox
from .config import get_settings
from .errors import Problem

TIMEOUT = 8
RECORD = 4096
SERVICES = ("fcm.googleapis.com", "push.services.mozilla.com", "notify.windows.com", "push.apple.com")  # and their subdomains
MOST = 10  # browsers per person


class Gone(Exception):
    """The browser said no more (or forgot us): its address can go."""


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    text = str(text or "")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _point(key) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


# ---------------------------------------------------------------- this server's key
def server_key(conn) -> ec.EllipticCurvePrivateKey:
    """Made once and kept (sealed) in the settings. When SECRET_KEY changes it can't be opened: a new one is made, and the
    browsers signed up with the old one have to say yes again."""
    for _ in range(2):
        row = conn.execute("SELECT value FROM setting WHERE key = 'push_key'").fetchone()
        if row:
            try:
                return ec.derive_private_key(int(secretbox.unseal(row[0])["d"]), ec.SECP256R1())
            except secretbox.CantOpen:
                conn.execute("DELETE FROM push_device")  # sealed with the old SECRET_KEY too
                conn.execute("DELETE FROM setting WHERE key = 'push_key' AND value = ?", (row[0],))
        key = ec.generate_private_key(ec.SECP256R1())  # two at once: the first one kept wins, the other reads it
        conn.execute("INSERT INTO setting VALUES ('push_key', ?) ON CONFLICT DO NOTHING", (secretbox.seal({"d": str(key.private_numbers().private_value)}),))
    raise RuntimeError("the push key couldn't be kept")


def public_key(conn) -> str:
    """What a browser needs to sign up (its applicationServerKey)."""
    return b64(_point(server_key(conn).public_key()))


# ---------------------------------------------------------------- a browser's subscription
def checked(sub) -> dict:
    """{endpoint, p256dh, auth} from what the browser gave (or from that, as stored), or Problem."""
    try:
        sub = json.loads(sub) if isinstance(sub, str) else sub
        endpoint, keys = str(sub["endpoint"]), sub.get("keys", sub)
        p256dh, auth = unb64(keys["p256dh"]), unb64(keys["auth"])
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)
    except Exception:
        raise Problem("this browser's answer doesn't look right. Reload the page and try again.")
    try:
        u = urlparse(endpoint)
        host, port = (u.hostname or "").lower(), u.port
    except ValueError:
        host, port = "", -1
    if u.scheme != "https" or len(endpoint) > 1000 or u.username or u.password or port not in (None, 443) or \
            not any(host == s or host.endswith("." + s) for s in SERVICES) or len(auth) != 16:
        raise Problem("Kutup only sends to the push services of Chrome, Firefox, Edge and Safari.")
    return {"endpoint": endpoint, "p256dh": b64(p256dh), "auth": b64(auth)}


# ---------------------------------------------------------------- sending
def encrypt(data: bytes, p256dh: bytes, auth: bytes, *, salt: bytes | None = None, sender: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    """RFC 8291: one aes128gcm record for this browser only. (`salt` and `sender` are fixed only by the test.)"""
    salt, sender = salt or os.urandom(16), sender or ec.generate_private_key(ec.SECP256R1())
    ua = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)
    as_public = _point(sender.public_key())
    shared = sender.exchange(ec.ECDH(), ua)
    ikm = HKDF(hashes.SHA256(), 32, auth, b"WebPush: info\x00" + p256dh + as_public).derive(shared)
    cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\x00").derive(ikm)
    header = salt + RECORD.to_bytes(4, "big") + bytes([len(as_public)]) + as_public
    return header + AESGCM(cek).encrypt(nonce, data + b"\x02", None)


def vapid(key: ec.EllipticCurvePrivateKey, endpoint: str, now: float | None = None) -> str:
    """RFC 8292: the Authorization header that says this server sent it."""
    u = urlparse(endpoint)
    base = get_settings().base_url
    claims = {"aud": f"{u.scheme}://{u.netloc}", "exp": int((now or time.time()) + 12 * 3600),
              "sub": base if base.startswith("https://") else "mailto:yukidama@localhost"}
    head = b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode()) + "." + \
        b64(json.dumps(claims, separators=(",", ":")).encode())
    r, s = decode_dss_signature(key.sign(head.encode(), ec.ECDSA(hashes.SHA256())))
    token = head + "." + b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={token}, k={b64(_point(key.public_key()))}"


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # only ever the push service itself


_opener = urllib.request.build_opener(_Stay)


def _push(endpoint: str, body: bytes, headers: dict) -> None:
    req = urllib.request.Request(endpoint, data=body, method="POST", headers=headers)
    with _opener.open(req, timeout=TIMEOUT) as r:
        r.read(1024)


def send(conn, sub: dict, message: dict) -> None:
    """Raises Gone when that browser doesn't want it any more, Problem/OSError for anything else."""
    sub = checked(sub)  # the list of services may only shrink: checked again
    data = json.dumps(message, ensure_ascii=False).encode()
    if len(data) > 3000:  # a push message holds about 4 kB: the text is shortened, never the JSON around it
        message = {**message, "body": message.get("body", "")[:1000] + "…"}
        data = json.dumps(message, ensure_ascii=False).encode()
    body = encrypt(data, unb64(sub["p256dh"]), unb64(sub["auth"]))
    headers = {"Authorization": vapid(server_key(conn), sub["endpoint"]), "Content-Encoding": "aes128gcm",
               "Content-Type": "application/octet-stream", "TTL": "86400", "Urgency": "normal"}
    try:
        _push(sub["endpoint"], body, headers)
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            raise Gone()
        raise
