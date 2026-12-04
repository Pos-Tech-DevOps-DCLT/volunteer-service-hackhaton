"""Shared fixtures for the volunteer-service tests.

``app.py`` has import-time side effects: it reads environment variables (and calls
``sys.exit(1)`` when ``AWS_DYNAMODB_TABLE`` is missing) and creates the DynamoDB
resource at module level. Every fixture here therefore prepares the environment and
the mocks *before* importing the module, and each test gets a freshly imported copy.
"""
import importlib
import sys
from unittest import mock

# With boto3.resource mocked, boto3.dynamodb.conditions is never imported as a side
# effect, and the GET route (boto3.dynamodb.conditions.Attr) would fail with
# AttributeError. Import it explicitly so the attribute exists on the boto3 package.
import boto3.dynamodb.conditions  # noqa: F401
import pytest

TEST_ENV = {
    "AWS_DYNAMODB_TABLE": "volunteers-test",
    "AWS_REGION": "us-east-1",
    # Fake credentials: a guarantee that nothing ever reaches the real AWS.
    "AWS_ACCESS_KEY_ID": "testing",
    "AWS_SECRET_ACCESS_KEY": "testing",
    "AWS_SESSION_TOKEN": "testing",
}


@pytest.fixture
def aws_env(monkeypatch):
    """Set every variable explicitly so a local .env cannot interfere."""
    for key, value in TEST_ENV.items():
        monkeypatch.setenv(key, value)
    return monkeypatch


@pytest.fixture
def boto3_resource():
    """Patch boto3.resource before app.py is imported; yields the mock."""
    with mock.patch("boto3.resource") as resource:
        yield resource


@pytest.fixture
def import_app(aws_env, boto3_resource):
    """Return a function that imports a fresh copy of the ``app`` module.

    ``load_dotenv`` is neutralised so that a developer's .env file can never
    re-populate a variable a test deliberately removed.
    """
    patcher = mock.patch("dotenv.load_dotenv")
    patcher.start()

    def _import():
        sys.modules.pop("app", None)
        return importlib.import_module("app")

    yield _import

    patcher.stop()
    sys.modules.pop("app", None)


@pytest.fixture
def app_module(import_app):
    module = import_app()
    module.app.config["TESTING"] = True
    return module


@pytest.fixture
def client(app_module):
    return app_module.app.test_client()


@pytest.fixture
def table(boto3_resource, app_module):
    """The mocked DynamoDB table the app is using."""
    tbl = boto3_resource.return_value.Table.return_value
    assert app_module.table is tbl
    return tbl
