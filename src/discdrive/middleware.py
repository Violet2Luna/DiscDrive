"""ASGI middleware: optional Basic auth and security headers."""

from __future__ import annotations

import base64
import secrets

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; "
        "img-src 'self' data: blob:; "
        "media-src 'self' blob:; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com https://cdn.jsdelivr.net; "
        "script-src 'self' https://cdn.jsdelivr.net 'wasm-unsafe-eval'; "
        "connect-src 'self' data: blob: https://cdn.jsdelivr.net; "
        "worker-src 'self' blob:; "
        "frame-src 'self'; "
        "object-src 'self'; "
        "base-uri 'none'; "
        "form-action 'self'; "
        "frame-ancestors 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
}

# Swagger UI is loaded from a CDN and initialized with an inline script. Keep
# that relaxed policy scoped to the documentation page only; the app itself
# stays on the strict policy above.
DOCS_PATHS = ("/api/docs",)
DOCS_CSP = (
    "default-src 'self'; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "media-src 'self' blob:; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "font-src 'self' data: https://fonts.gstatic.com https://cdn.jsdelivr.net; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "connect-src 'self'; "
    "frame-src 'self'; "
    "object-src 'self'; "
    "base-uri 'none'; "
    "form-action 'self'; "
    "frame-ancestors 'self'"
)


class BasicAuthMiddleware:
    def __init__(self, app: ASGIApp, credentials: str | None) -> None:
        self.app = app
        self.expected: bytes | None = None
        if credentials:
            user, _, password = credentials.partition(":")
            self.expected = f"{user}:{password}".encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self.expected is None:
            await self.app(scope, receive, send)
            return
        if scope["path"] == "/api/health":
            await self.app(scope, receive, send)
            return

        header = Headers(scope=scope).get("authorization", "")
        if header[:6].lower() == "basic ":
            try:
                token = base64.b64decode(header[6:].strip(), validate=True)
            except (ValueError, TypeError):
                token = b""
            if secrets.compare_digest(token, self.expected):
                await self.app(scope, receive, send)
                return

        response = PlainTextResponse(
            "Authentication required.",
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="DiscDrive", charset="UTF-8"'},
        )
        await response(scope, receive, send)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for key, value in SECURITY_HEADERS.items():
                    if key == "Content-Security-Policy" and scope["path"].startswith(
                        DOCS_PATHS
                    ):
                        value = DOCS_CSP
                    headers[key] = value
                # API data changes constantly (uploads, folders); never let a
                # browser serve a stale listing after an upload completes.
                # Static assets must revalidate too: after a UI update, a cached
                # old script paired with new markup can break the whole page.
                path = scope["path"]
                if "Cache-Control" not in headers:
                    if path.startswith("/api/"):
                        headers["Cache-Control"] = "no-store"
                    elif path.startswith("/static/"):
                        headers["Cache-Control"] = "no-cache"
            await send(message)

        await self.app(scope, receive, send_with_headers)
