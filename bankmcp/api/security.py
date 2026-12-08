from __future__ import annotations

import hmac

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


class SecurityMiddleware:
    """Pure-ASGI guard (safe for streaming/MCP responses).

    * origin_verify - shared secret that CloudFront injects as `X-Origin-Verify`; requests that reach
      API Gateway directly (bypassing CloudFront / WAF) are rejected with 403.
    * api_key       - `X-API-Key: <key>` or `Authorization: Bearer <key>` for every path except /health.
    Both are no-ops when unset, so local development needs no configuration."""

    def __init__(self, app: ASGIApp, api_key: str | None = None, origin_verify: str | None = None,
                 open_paths: tuple[str, ...] = ("/health",)):  # fmt: skip
        self.app, self.api_key, self.origin_verify, self.open_paths = app, api_key, origin_verify, open_paths

    @staticmethod
    def _eq(a: str, b: str) -> bool:
        return hmac.compare_digest(a.encode(), b.encode())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] == "OPTIONS":
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        if self.origin_verify and not self._eq(headers.get("x-origin-verify", ""), self.origin_verify):
            return await JSONResponse({"detail": "forbidden"}, status_code=403)(scope, receive, send)
        if self.api_key and scope["path"] not in self.open_paths:
            supplied = headers.get("x-api-key") or headers.get("authorization", "").removeprefix("Bearer ").strip()
            if not self._eq(supplied, self.api_key):
                return await JSONResponse({"detail": "invalid or missing API key"}, status_code=401)(scope, receive, send)
        await self.app(scope, receive, send)
