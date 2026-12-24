"""Screenshot pages of the running demo with headless Edge (Chrome DevTools Protocol), logged in as kutup.
usage (Git Bash: prefix MSYS_NO_PATHCONV=1):  python scripts/screenshot.py <out_dir> <width> / /month ..."""
import asyncio
import base64
import http.cookiejar
import json
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

import websockets

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
import os as _os
BASE = _os.environ.get("SHOT_BASE", "http://127.0.0.1:8000")  # e.g. http://localhost:8000
PORT = int(_os.environ.get("SHOT_PORT", "9333"))  # another one to run two at the same time


def login_cookie() -> str:
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    # SHOT_USER / SHOT_PASS: another account (e.g. checking a real server); never written anywhere
    who = {"username": _os.environ.get("SHOT_USER", "kutup"), "password": _os.environ.get("SHOT_PASS", "kutup")}
    op.open(BASE + "/login", urllib.parse.urlencode(who).encode())
    return next(c.value for c in jar if c.name == "yd_session")


def logout(cookie: str) -> None:
    """End the session this run made, so screenshot runs don't pile up in settings → where you're logged in."""
    import re
    try:
        req = urllib.request.Request(BASE + "/settings", headers={"Cookie": f"yd_session={cookie}"})
        csrf = re.search(r'name="csrf" value="([^"]+)"', urllib.request.urlopen(req).read().decode())
        if csrf:
            urllib.request.urlopen(urllib.request.Request(
                BASE + "/logout", data=urllib.parse.urlencode({"csrf": csrf.group(1)}).encode(),
                headers={"Cookie": f"yd_session={cookie}"}))
    except Exception:
        pass  # (a redirect to /login after logout is fine too)


async def main(out: Path, width: int, paths: list[str]):
    out.mkdir(parents=True, exist_ok=True)
    prof = tempfile.mkdtemp(prefix="edge-shot-")
    cookie = None
    proc = subprocess.Popen([EDGE, "--headless=new", f"--remote-debugging-port={PORT}", f"--user-data-dir={prof}",
                             "--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-gpu", "--hide-scrollbars", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json"))
                page = next(t for t in tabs if t["type"] == "page" and t["url"] == "about:blank")
                break
            except Exception:
                time.sleep(0.2)
        import os
        cookie = None if os.environ.get("NO_LOGIN") else login_cookie()  # NO_LOGIN=1: see pages as a visitor
        async with websockets.connect(page["webSocketDebuggerUrl"], max_size=50_000_000) as ws:
            n = 0
            problems: list[str] = []  # console errors, uncaught exceptions, CSP refusals — printed per page

            async def cmd(method, params=None):
                nonlocal n
                n += 1
                await ws.send(json.dumps({"id": n, "method": method, "params": params or {}}))
                while True:
                    msg = json.loads(await ws.recv())
                    if msg.get("id") == n:
                        return msg.get("result", {})
                    m, prm = msg.get("method"), msg.get("params", {})
                    if m == "Log.entryAdded" and prm["entry"]["level"] in ("error", "warning"):
                        problems.append(f"{prm['entry']['level']}: {prm['entry']['text'][:300]}")
                    elif m == "Runtime.exceptionThrown":
                        problems.append("exception: " + prm["exceptionDetails"].get("exception", {}).get("description", prm["exceptionDetails"].get("text", ""))[:300])
                    elif m == "Runtime.consoleAPICalled" and prm.get("type") in ("error", "warning"):
                        problems.append("console: " + " ".join(str(a.get("value", a.get("description", ""))) for a in prm.get("args", []))[:300])

            await cmd("Network.enable")
            await cmd("Page.enable")
            await cmd("Log.enable")
            await cmd("Runtime.enable")
            await cmd("Emulation.setFocusEmulationEnabled", {"enabled": True})  # focus events fire like in a real window
            if cookie:
                await cmd("Network.setCookie", {"name": "yd_session", "value": cookie, "domain": urllib.parse.urlparse(BASE).hostname, "path": "/"})
            await cmd("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False})
            for i, spec in enumerate(paths):
                # a page can be followed by steps, separated by "|": JavaScript to run, or "type:text" to really type
                path, *steps = spec.split("|")
                await cmd("Page.navigate", {"url": BASE + path})
                for _ in range(100):
                    await asyncio.sleep(0.1)
                    st = await cmd("Runtime.evaluate", {"expression": "document.readyState + ' | ' + document.title", "returnByValue": True})
                    val = st.get("result", {}).get("value", "")
                    if val.startswith("complete"):
                        break
                print(path, "->", val)
                await asyncio.sleep(0.4)
                for step in steps:
                    if step.startswith("type:"):
                        await cmd("Input.insertText", {"text": step[5:]})
                    elif step.startswith("key:"):  # a real key press, e.g. key:Enter / key:Escape
                        name = step[4:]
                        codes = {"Enter": (13, "\r"), "Escape": (27, ""), "Tab": (9, "")}
                        vk, text = codes.get(name, (0, ""))
                        down = {"type": "keyDown", "key": name, "code": name, "windowsVirtualKeyCode": vk}
                        await cmd("Input.dispatchKeyEvent", {**down, **({"text": text} if text else {})})
                        await cmd("Input.dispatchKeyEvent", {"type": "keyUp", "key": name, "code": name,
                                                             "windowsVirtualKeyCode": vk})
                    else:
                        r = await cmd("Runtime.evaluate", {"expression": step, "awaitPromise": True})
                        if "exceptionDetails" in r:
                            print("  step failed:", r["exceptionDetails"].get("text"), step[:80])
                    await asyncio.sleep(0.4)
                for line in dict.fromkeys(problems):
                    print("  !", line)
                problems.clear()
                shot = await cmd("Page.captureScreenshot", {"format": "png"})
                f = out / f"{i:02d}-{width}.png"
                f.write_bytes(base64.b64decode(shot["data"]))
                print(f)
    finally:
        if cookie:
            logout(cookie)
        proc.terminate()


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    asyncio.run(main(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]))
