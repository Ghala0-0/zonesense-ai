"""ZoneSense server entrypoint supporting HTTP (local dev) and TLS 1.2+ HTTPS (NFR13)."""

from __future__ import annotations

import os
import socket
import ssl

from waitress import serve

from zonesense.app import create_app

app = create_app()


def _build_ssl_context() -> ssl.SSLContext | None:
    cert = os.getenv("TLS_CERT_PATH")
    key = os.getenv("TLS_KEY_PATH")
    if cert and key and os.path.exists(cert) and os.path.exists(key):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2  # NFR13: TLS 1.2 or higher
        ctx.load_cert_chain(certfile=cert, keyfile=key)
        return ctx
    return None


def _find_available_port(host: str, preferred_port: int) -> int:
    for port in range(preferred_port, min(preferred_port + 20, 65536)):
        try:
            with socket.create_server((host, port)):
                return port
        except OSError:
            continue
    raise RuntimeError(f"No available port starting at {preferred_port} on {host}.")


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    preferred_port = int(os.getenv("PORT", "5000"))
    port = _find_available_port(host, preferred_port)
    ssl_ctx = _build_ssl_context()
    scheme = "https" if ssl_ctx else "http"
    display_host = "127.0.0.1" if host == "0.0.0.0" else host
    print(f"ZoneSense running at {scheme}://{display_host}:{port}", flush=True)
    if ssl_ctx:
        app.run(host=host, port=port, debug=False, ssl_context=ssl_ctx)
    else:
        serve(app, host=host, port=port, threads=8)
