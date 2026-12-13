import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from aiohttp import ClientResponse, ClientSession

SAMPLE_FIXTURE = Path(__file__).parent / "fixtures" / "prosegur.json"


def pytest_addoption(parser):
    parser.addoption(
        "--prosegur-fixture",
        type=Path,
        action="append",
        default=[],
        help="replay an additional Prosegur capture offline (can be repeated)",
    )


def pytest_generate_tests(metafunc):
    if "replay_fixture_path" in metafunc.fixturenames:
        paths = [SAMPLE_FIXTURE, *metafunc.config.getoption("--prosegur-fixture")]
        metafunc.parametrize(
            "replay_fixture_path", paths, ids=[path.name for path in paths]
        )


@pytest.fixture
def make_response():
    def make_response(*, status=200, reason="OK", payload=None, body=b""):
        response = Mock(spec=ClientResponse, status=status, reason=reason)
        response.json.return_value = payload
        response.read.return_value = body
        response.text.return_value = body.decode("utf-8", errors="replace")
        return response

    return make_response


@pytest.fixture
def session(make_response):
    session = MagicMock(spec=ClientSession, closed=False)
    session.post = AsyncMock(
        return_value=make_response(payload={"data": {"token": "token"}})
    )
    session.request = AsyncMock()
    session.__aenter__.return_value = session
    return session


@pytest.fixture
def prosegur_fixtures():
    return json.loads(SAMPLE_FIXTURE.read_text(encoding="utf-8"))
