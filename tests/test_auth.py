import asyncio
from unittest.mock import AsyncMock, call

import pytest

from pyprosegur.auth import Auth, SMART_SERVER_WS
from pyprosegur.exceptions import BackendError, NotFound


@pytest.fixture
def auth(session):
    return Auth(session, "test-user", "test-password", "PT")


@pytest.fixture
def skip_retry_delays(monkeypatch):
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())


@pytest.mark.parametrize(
    ("country", "origin", "referer", "login_origin"),
    [
        (
            "PT",
            "https://smart.prosegur.com/smart-individuo",
            "https://smart.prosegur.com/smart-individuo/login.html",
            "Web",
        ),
        (
            "ES",
            "https://alarmas.movistarproseguralarmas.es",
            "https://alarmas.movistarproseguralarmas.es/smart-mv/login.html",
            "WebM",
        ),
    ],
)
async def test_login_sends_country_settings_and_stores_token(
    session, country, origin, referer, login_origin
):
    auth = Auth(session, "test-user", "test-password", country)

    await auth.login()

    session.post.assert_awaited_once()
    args, kwargs = session.post.await_args
    assert args == (f"{SMART_SERVER_WS}/access/login",)
    assert kwargs["headers"]["Origin"] == origin
    assert kwargs["headers"]["Referer"] == referer
    assert kwargs["json"] == {
        "user": "test-user",
        "password": "test-password",
        "language": "en_GB",
        "origin": login_origin,
        "platform": "smart2",
        "provider": None,
    }
    assert auth.headers["X-Smart-Token"] == "token"


def test_unsupported_country_is_rejected(session):
    with pytest.raises(ValueError, match="XX"):
        Auth(session, "test-user", "test-password", "XX")


async def test_login_rejects_invalid_credentials(auth, session, make_response):
    response = make_response(status=401, reason="Unauthorized")
    session.post.return_value = response

    with pytest.raises(ConnectionRefusedError, match="401 Unauthorized"):
        await auth.login()

    assert "X-Smart-Token" not in auth.headers
    response.json.assert_not_awaited()


async def test_request_logs_in_once_and_reuses_token(auth, session, make_response):
    response = make_response()
    session.request.return_value = response

    assert await auth.request("GET", "/installation") is response
    assert await auth.request("GET", "/other", params={"limit": 1}) is response

    session.post.assert_awaited_once()
    assert session.request.await_args_list == [
        call("GET", f"{SMART_SERVER_WS}/installation", headers=auth.headers),
        call(
            "GET", f"{SMART_SERVER_WS}/other", params={"limit": 1}, headers=auth.headers
        ),
    ]
    assert auth.headers["X-Smart-Token"] == "token"


@pytest.mark.xfail(
    strict=True, raises=TypeError, reason="Auth.request passes headers twice"
)
async def test_request_merges_custom_headers_on_first_login(
    auth, session, make_response
):
    session.request.return_value = make_response()

    await auth.request("GET", "/installation", headers={"X-Test": "custom"})

    sent_headers = session.request.await_args.kwargs["headers"]
    assert sent_headers["X-Test"] == "custom"
    assert sent_headers["X-Smart-Token"] == "token"
    assert sent_headers["Origin"] == auth.headers["Origin"]
    assert "X-Test" not in auth.headers


async def test_request_refreshes_rejected_token(
    auth, session, make_response, skip_retry_delays
):
    auth.headers["X-Smart-Token"] = "expired"
    session.post.return_value = make_response(payload={"data": {"token": "renewed"}})
    rejected = make_response(status=401)
    accepted = make_response()
    tokens = []

    async def request(method, url, *, headers):
        tokens.append(headers["X-Smart-Token"])
        return rejected if len(tokens) == 1 else accepted

    session.request.side_effect = request

    assert await auth.request("GET", "/installation") is accepted
    assert tokens == ["expired", "renewed"]
    session.post.assert_awaited_once()


@pytest.mark.parametrize(("status", "error"), [(404, NotFound), (503, BackendError)])
async def test_request_translates_http_errors(
    auth, session, make_response, status, error
):
    auth.headers["X-Smart-Token"] = "token"
    session.request.return_value = make_response(status=status)

    with pytest.raises(error):
        await auth.request("GET", "/installation")

    session.request.assert_awaited_once()
    session.post.assert_not_awaited()
    assert auth.headers["X-Smart-Token"] == "token"


async def test_request_stops_after_three_connection_errors(
    auth, session, skip_retry_delays
):
    auth.headers["X-Smart-Token"] = "token"
    session.request.side_effect = ConnectionError("connection lost")

    with pytest.raises(ConnectionError, match="connection lost"):
        await auth.request("GET", "/installation")

    assert session.request.await_count == 3
    session.post.assert_not_awaited()


async def test_request_rejects_closed_session(auth, session, skip_retry_delays):
    session.closed = True

    with pytest.raises(ConnectionError, match="closed"):
        await auth.request("GET", "/installation")

    session.post.assert_not_awaited()
    session.request.assert_not_awaited()
