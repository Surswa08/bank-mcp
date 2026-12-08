from __future__ import annotations

from functools import lru_cache

from bankmcp.config import Settings, get_settings
from bankmcp.repositories.base import Repository
from bankmcp.repositories.json_repo import JsonRepository
from bankmcp.repositories.sql_repo import SqlRepository


def build_repository(
    settings: Settings | None = None,
    *,
    data_source: str | None = None,
    json_path: str | None = None,
    database_url: str | None = None,
) -> Repository:
    s = settings or get_settings()
    kind = data_source or s.data_source
    if kind == "db":
        return SqlRepository(database_url or s.database_url)
    return JsonRepository(json_path or s.json_path, ttl=s.cache_ttl_seconds)


@lru_cache
def get_repository() -> Repository:
    return build_repository()
