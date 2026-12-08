from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from bankmcp import __version__
from bankmcp.api.routes import cashflow, fraud, system, transactions
from bankmcp.api.security import SecurityMiddleware
from bankmcp.config import get_settings
from bankmcp.mcp_server import build_mcp


def create_app() -> FastAPI:
    settings = get_settings()
    mcp = build_mcp()
    mcp_app = mcp.streamable_http_app()  # must be created before session_manager is touched

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(
        title="Bank MCP API",
        version=__version__,
        description="Credit / debit / cash-flow analytics and fraud scoring. The same capabilities are exposed as MCP tools at /mcp.",
        lifespan=lifespan,
    )
    for module in (system, transactions, cashflow, fraud):
        app.include_router(module.router)
    app.mount("/", mcp_app)  # serves POST /mcp; registered last so REST routes win

    app.add_middleware(SecurityMiddleware, api_key=settings.api_key, origin_verify=settings.origin_verify)
    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["*"])
    return app


app = create_app()
