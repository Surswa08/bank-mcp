from __future__ import annotations

from fastapi import Depends

from bankmcp.container import Services, get_services


def services(s: Services = Depends(get_services)) -> Services:  # noqa: B008
    return s
