import time

import pytest

from data import SQLiteStorage
from repository import GameRepository


@pytest.fixture
def storage(tmp_path):
    storage = SQLiteStorage(
        tmp_path / "gamevault.db",
        tmp_path / "backup.db",
        tmp_path / "missing.json",
    )
    yield storage


@pytest.fixture
def repository(storage):
    repository = GameRepository(storage)
    repository.getHeroes()
    return repository


@pytest.fixture
def database_connection(storage):
    connection = storage._connect()
    try:
        yield connection
    finally:
        connection.close()


@pytest.fixture
def wait_until():
    def check(condition, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if condition():
                return True
            time.sleep(0.005)
        return condition()

    return check
