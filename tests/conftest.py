import os

import psycopg
import pytest

from shelf import db
from shelf.datasets import catalog

ADMIN_URL = os.environ.get("SHELF_TEST_ADMIN_URL", "postgresql://shelf:shelf@localhost:5432/postgres")
TEST_URL = os.environ.get("SHELF_TEST_DATABASE_URL", "postgresql://shelf:shelf@localhost:5432/shelf_test")


@pytest.fixture(scope="module")
def conn():
    """A freshly created database per test module, with all migrations applied."""
    try:
        admin = psycopg.connect(ADMIN_URL, autocommit=True)
    except psycopg.OperationalError as e:
        pytest.skip(f"PostgreSQL not available: {e}")
    admin.execute("DROP DATABASE IF EXISTS shelf_test WITH (FORCE)")
    admin.execute("CREATE DATABASE shelf_test")
    c = db.connect(TEST_URL)
    db.migrate(c)
    catalog.sync(c)
    yield c
    c.close()
    admin.close()
