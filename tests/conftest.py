from __future__ import annotations

import pytest

from bankmcp.config import Settings
from bankmcp.container import build_services
from bankmcp.repositories.json_repo import JsonRepository
from bankmcp.repositories.sql_repo import SqlRepository


@pytest.fixture(scope="session")
def json_repo():
    return JsonRepository("data/sample")


@pytest.fixture(scope="session")
def services(json_repo):
    return build_services(json_repo, Settings())


@pytest.fixture()
def sql_repo(tmp_path, json_repo):
    repo = SqlRepository(f"sqlite:///{tmp_path}/bank.db")
    repo.replace_all(json_repo.organization(), json_repo.accounts(), json_repo.transactions())
    return repo
