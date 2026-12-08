"""AWS Lambda entrypoint (API Gateway HTTP API payload v2 -> ASGI via Mangum).

A fresh app is built per invocation on purpose: Mangum runs the ASGI lifespan (start AND stop) on every
invocation, and MCP's StreamableHTTPSessionManager.run() may only be entered once per instance. The heavy
objects (settings, repository, fitted fraud model) live in module-level caches, so a warm invoke stays cheap."""
from __future__ import annotations

from mangum import Mangum

from bankmcp.api.main import create_app


def handler(event, context):
    return Mangum(create_app(), lifespan="auto")(event, context)
