import asyncio
import logging
import mimetypes
import secrets
from contextlib import AsyncExitStack, asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Route

from . import jobs
from .auth import LoginRequired, ensure_owner, load_user
from .config import KNOWN_PASSWORDS, KNOWN_SECRET_KEYS, ROOT_DIR, get_settings
from .db import connect, init_storage
from .errors import Problem
from .routes import accounts, admin, api, budgets, charts, goals, home, inout, month, people, plans, reminders, settings, stretch, transactions
from .scope import Missing
from .web import asset_version, back, redirect, render

log = logging.getLogger("kutup")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


class QuietLog(logging.Filter):
    """The access log says which page, not what was searched for, nor the secret part of a link."""

    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5:
            a = list(record.args)
            path = str(a[2]).split("?")[0]
            a[2] = next((p + "…" for p in ("/calendar/", "/reset/") if path.startswith(p)), path)
            record.args = tuple(a)
        return True


logging.getLogger("uvicorn.access").addFilter(QuietLog())
MAX_BODY = 2 * 1024 * 1024
UPLOADS = {"/import": 6, "/add": 64, "/transactions/": 64, "/bring": 1024}  # MB, for forms with files in them


def most_for(path: str) -> int:
    return next((mb * 1024 * 1024 for p, mb in UPLOADS.items() if path == p or (p[-1] == "/" and path.startswith(p) and path[len(p):].isdigit())), MAX_BODY)


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    if s.owner_password in KNOWN_PASSWORDS or s.secret_key in KNOWN_SECRET_KEYS:
        if s.base_url.startswith("https://"):
            raise RuntimeError("OWNER_PASSWORD / SECRET_KEY are still the examples. Change them in .env first.")
        log.warning("OWNER_PASSWORD / SECRET_KEY are still the defaults. Change them in .env!")
    init_storage()
    conn = connect()
    try:
        ensure_owner(conn)
    finally:
        conn.close()
    task = asyncio.create_task(jobs.loop())
    async with AsyncExitStack() as also:
        if s.mcp:
            from . import mcp_server
            await also.enter_async_context(mcp_server.running(app))
        yield
    task.cancel()


class BodyLimit:
    """Refuses bodies that are far bigger than any form here, counted as they arrive (Content-Length can lie)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        size, most = 0, most_for(scope["path"])

        async def limited():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > most:
                raise StarletteHTTPException(413)
            return message
        length = dict(scope["headers"]).get(b"content-length", b"0")
        if length.isdigit() and int(length) > most:
            return await PlainTextResponse("that's too much at once.", 413)(scope, receive, send)
        await self.app(scope, limited, send)


def create_app() -> FastAPI:
    mimetypes.add_type("font/woff2", ".woff2")  # not every system knows it (Windows, slim Docker images)
    app = FastAPI(title="Yukidama", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        # a form sent from a dialog: tell the script where to go instead of having it fetch the whole page
        if request.headers.get("x-dialog") == "1" and response.status_code == 303:
            moved = Response(status_code=204, headers={"X-Location": response.headers["location"]})
            moved.raw_headers += [(k, v) for k, v in response.raw_headers if k == b"set-cookie"]
            response = moved
        h = response.headers
        h.setdefault("X-Robots-Tag", "noindex, nofollow")
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("Referrer-Policy", "same-origin")
        h.setdefault("X-Frame-Options", "DENY")
        if request.url.scheme == "https":
            h.setdefault("Strict-Transport-Security", "max-age=31536000")
        if request.url.path.startswith("/static/"):
            versioned = request.query_params.get("v") == asset_version()
            h.setdefault("Cache-Control", "public, max-age=31536000, immutable" if versioned else "public, max-age=86400")
        else:
            h.setdefault("Cache-Control", "no-store")
        return response

    app.add_middleware(BodyLimit)
    app.mount("/static", StaticFiles(directory=ROOT_DIR / "static"), name="static")
    for r in (people, home, transactions, month, budgets, accounts, plans, goals, stretch, charts, inout, api, reminders, settings, admin):
        app.include_router(r.router)

    if get_settings().mcp:  # only loaded when it's on, the library eats a lot of memory
        from . import mcp_server
        app.router.routes.append(Route("/mcp", endpoint=mcp_server.Door()))

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"ok": True}

    @app.get("/robots.txt", include_in_schema=False)
    def robots():
        return PlainTextResponse("User-agent: *\nDisallow: /\n")

    def _page(request: Request, code: int, error_id: str = ""):
        conn = connect()
        try:
            load_user(request, conn)
            return render(request, "error.html", {"code": code, "error_id": error_id}, status_code=code)
        finally:
            conn.close()

    @app.exception_handler(LoginRequired)
    async def login_required(request: Request, exc: LoginRequired):
        if request.headers.get("hx-request") or request.headers.get("x-dialog"):
            return Response(status_code=204, headers={"HX-Redirect": "/login", "X-Location": "/login"})
        nxt = request.url.path + (f"?{request.url.query}" if request.url.query else "") if request.method == "GET" else "/"
        return RedirectResponse(f"/login?next={quote(nxt)}" if nxt != "/" else "/login", status_code=303)

    @app.exception_handler(api.Refused)
    async def refused(request: Request, exc: api.Refused):
        return api.answer(exc)

    @app.exception_handler(Problem)
    async def problem(request: Request, exc: Problem):
        """Something the person typed: back to where they were, with the reason."""
        if request.url.path.startswith("/api/"):
            return api.answer(exc)
        if request.headers.get("x-dialog") == "1":
            return JSONResponse({"error": str(exc)}, 422)
        return redirect(back(request), str(exc))

    @app.exception_handler(Missing)
    async def missing(request: Request, exc: Missing):
        if request.url.path.startswith("/api/"):
            return api.answer(exc)
        return _page(request, 404)

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(OverflowError)        # an id with 30 digits: it can't be in the database
    @app.exception_handler(UnicodeEncodeError)   # half an emoji: it can't be stored
    async def bad_input(request: Request, exc: Exception):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"ok": False, "error": "that isn't what this address expects."}, 422)
        return _page(request, 404 if request.method == "GET" else 400)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        return _page(request, 404 if exc.status_code in (404, 405) else exc.status_code if exc.status_code < 500 else 500)

    @app.exception_handler(Exception)
    async def server_error(request: Request, exc: Exception):
        error_id = secrets.token_hex(4)
        # the path only: no amounts, names or notes in the log
        log.error("unhandled error on %s %s (error id %s)", request.method, request.url.path, error_id, exc_info=exc)
        try:
            return _page(request, 500, error_id)
        except Exception:
            return HTMLResponse(f"<h1>something fell off the shelf</h1><p>error id: {error_id}</p>", 500)

    return app


app = create_app()
