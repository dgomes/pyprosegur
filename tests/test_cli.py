from unittest.mock import Mock

import pytest
from asyncclick.testing import CliRunner

import cli
from pyprosegur.auth import SMART_SERVER_WS


@pytest.fixture
def session_factory(session, monkeypatch):
    factory = Mock(return_value=session)
    monkeypatch.setattr(cli.aiohttp, "ClientSession", factory)
    return factory


async def test_status_command_prints_refreshed_panel_status(
    session, session_factory, make_response, prosegur_fixtures
):
    session.request.side_effect = [
        make_response(payload=prosegur_fixtures["installations"]),
        make_response(payload=prosegur_fixtures["panel_status"]["panel-1"]),
    ]

    result = await CliRunner().invoke(
        cli.prosegur, ["test-user", "test-password", "PT", "status", "contract-1"]
    )

    assert result.exit_code == 0, result.exception
    assert result.output.strip() == "Status.DISARMED"
    session_factory.assert_called_once()
    assert [request.args for request in session.request.await_args_list] == [
        ("GET", f"{SMART_SERVER_WS}/installation"),
        ("GET", f"{SMART_SERVER_WS}/installation/panel-1/panel-status"),
    ]


async def test_cli_rejects_unsupported_country(session_factory):
    result = await CliRunner().invoke(
        cli.prosegur, ["test-user", "test-password", "XX", "list-install"]
    )

    assert result.exit_code == 2
    assert "Invalid value for" in result.output
    assert "XX" in result.output
    session_factory.assert_not_called()
