"""Start the server with host/port from config/config.yml:  python -m app"""
import uvicorn

from .config import config_file, get_settings


def main() -> None:
    import sys
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    s = get_settings()
    print(f"🦊 {s.title} on http://{s.host}:{s.port}  (config: {config_file()})")
    uvicorn.run(
        "app.main:app",
        host=s.host,
        port=s.port,
        proxy_headers=True,
        forwarded_allow_ips=s.trusted_proxies,
    )


if __name__ == "__main__":
    main()
