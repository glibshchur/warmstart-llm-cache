import os
from uuid import uuid4

import pytest
from redis.exceptions import RedisError

from warmstart.exact import connect


@pytest.fixture
def redis():
    client = connect()
    try:
        client.ping()
    except RedisError:
        if os.environ.get("CI"):
            pytest.fail("CI has to test against a real Redis")
        pytest.skip("needs Redis: run `make redis` first")
    return client


@pytest.fixture
def namespace(redis):
    """A corner of Redis for one test, so nothing else in there is read or removed."""
    name = f"test-{uuid4().hex}"
    yield name
    for key in redis.scan_iter(f"{name}:*"):
        redis.delete(key)
