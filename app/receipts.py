"""Photos of receipts. Every picture is drawn anew as WebP, so nothing but the picture is kept (no place, no phone model),
and it's only ever sent to the person it belongs to."""
import io
import logging
import secrets
from pathlib import Path

from .config import get_settings
from .errors import Problem
from .scope import Scope

log = logging.getLogger("kutup.receipts")
MAX_SIDE = 2200
MAX_FILE = 20 * 1024 * 1024
MAX_PIXELS = 60_000_000
PER_TX = 6


def folder() -> Path:
    p = get_settings().data_dir / "receipts"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _picture(raw: bytes) -> tuple[bytes, int, int]:
    from PIL import Image, ImageOps
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    try:
        im = Image.open(io.BytesIO(raw))
        if im.format not in ("JPEG", "PNG", "WEBP", "HEIF", "MPO", "GIF"):
            raise Problem("a receipt has to be a photo (JPG, PNG, WebP or HEIC).")
        if im.width * im.height > MAX_PIXELS:
            raise Problem("that photo is too big.")
        im = ImageOps.exif_transpose(im)
        im.thumbnail((MAX_SIDE, MAX_SIDE))
        im = im.convert("RGB")
        out = io.BytesIO()
        im.save(out, "WEBP", quality=80, method=4)
    except Problem:
        raise
    except Exception:
        raise Problem("Kutup can't open that photo. Try a JPG or a PNG.")
    return out.getvalue(), im.width, im.height


def add(me: Scope, tx_id: int, raw: bytes) -> int:
    me.one("tx", tx_id)
    if len(raw) > MAX_FILE:
        raise Problem("that photo is too big (20 MB at most).")
    if me.value("SELECT count(*) FROM receipt WHERE user_id = :me AND tx_id = :t", {"t": tx_id}) >= PER_TX:
        raise Problem(f"{PER_TX} photos per entry are enough.")
    data, w, h = _picture(raw)
    name = secrets.token_hex(16) + ".webp"
    (folder() / name).write_bytes(data)
    try:
        return me.insert("receipt", tx_id=tx_id, file=name, width=w, height=h, size=len(data))
    except Exception:
        (folder() / name).unlink(missing_ok=True)
        raise


def add_from(me: Scope, tx_id: int, form) -> int:
    n = 0
    for f in form.getlist("receipt") if hasattr(form, "getlist") else []:
        if getattr(f, "filename", "") and hasattr(f, "file"):
            raw = f.file.read(MAX_FILE + 1)
            if raw:
                add(me, tx_id, raw)
                n += 1
    return n


def of(me: Scope, tx_id: int):
    return me.rows("SELECT * FROM receipt WHERE user_id = :me AND tx_id = :t ORDER BY id", {"t": tx_id})


def path_of(me: Scope, id_) -> Path:
    return folder() / Path(me.one("receipt", id_)["file"]).name


def remove(me: Scope, id_) -> None:
    """The row goes now; sweep() removes the file."""
    me.delete("receipt", me.one("receipt", id_)["id"])


def sweep(conn) -> int:
    """Delete photos nobody has any more (the entry left the trash, the person was deleted). Files younger than an hour stay:
    their row may still be on its way."""
    import time
    conn.execute("DELETE FROM receipt WHERE tx_id IS NULL")
    known, n = {r[0] for r in conn.execute("SELECT file FROM receipt")}, 0
    for f in folder().glob("*.webp"):
        if f.name not in known and time.time() - f.stat().st_mtime > 3600:
            f.unlink(missing_ok=True)
            n += 1
    return n
