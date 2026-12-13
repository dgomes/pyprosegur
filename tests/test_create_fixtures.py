import json
from unittest.mock import Mock

import pytest

import create_fixtures
from pyprosegur.auth import SMART_SERVER_WS


@pytest.fixture
def capture_session(session, monkeypatch):
    monkeypatch.setattr("builtins.input", Mock(return_value="private-user"))
    monkeypatch.setattr(
        create_fixtures, "getpass", Mock(return_value="private-password")
    )
    monkeypatch.setattr(create_fixtures, "ClientSession", Mock(return_value=session))
    return session


@pytest.fixture
def installations_response(make_response):
    return make_response(
        payload={
            "result": {"code": 200, "message": "Internal account details"},
            "data": [
                {
                    "contractId": "real-contract",
                    "installationId": "real panel",
                    "description": "Private address",
                    "status": "AT",
                    "detectors": [
                        {
                            "id": "real-camera",
                            "type": "Camera",
                            "description": "Private room",
                        }
                    ],
                }
            ],
        }
    )


def test_capture_writes_anonymized_fixtures(
    capture_session, installations_response, make_response, tmp_path, monkeypatch
):
    monkeypatch.setattr(create_fixtures, "FIXTURE_DIR", tmp_path)
    capture_session.request.side_effect = [
        installations_response,
        make_response(
            payload={"data": {"status": "DA", "serialNumber": "real-serial"}}
        ),
    ]
    output = tmp_path / "prosegur-fixtures.json"

    create_fixtures.main(["pt"])

    assert json.loads(output.read_text(encoding="utf-8")) == {
        "installations": {
            "result": {"code": 200},
            "data": [
                {
                    "contractId": "contract-1",
                    "installationId": "panel-1",
                    "description": "Installation 1",
                    "status": "AT",
                    "detectors": [
                        {
                            "id": "device-1-1",
                            "type": "Camera",
                            "description": "Camera 1",
                        }
                    ],
                }
            ],
        },
        "panel_status": {"panel-1": {"data": {"status": "DA"}}},
    }
    capture_session.post.assert_awaited_once()
    assert [request.args for request in capture_session.request.await_args_list] == [
        ("GET", f"{SMART_SERVER_WS}/installation"),
        ("GET", f"{SMART_SERVER_WS}/installation/real%20panel/panel-status"),
    ]
    capture_session.__aexit__.assert_awaited_once()


@pytest.mark.parametrize(
    ("name", "current", "target"), [("arm", "DA", "AT"), ("disarm", "AT", "DA")]
)
def test_capture_records_live_command(
    capture_session,
    installations_response,
    make_response,
    tmp_path,
    monkeypatch,
    name,
    current,
    target,
):
    monkeypatch.setattr(create_fixtures, "FIXTURE_DIR", tmp_path)
    installations_response.json.return_value["data"].insert(
        0,
        {
            "contractId": "other-contract",
            "installationId": "other-panel",
            "status": "AT",
            "detectors": [],
        },
    )
    capture_session.request.side_effect = [
        installations_response,
        make_response(payload={"data": {"status": "AT"}}),
        make_response(payload={"data": {"status": current}}),
        make_response(body=b"Private backend response"),
    ]
    output = tmp_path / f"prosegur-{name}.json"

    create_fixtures.main(["PT", "--command", name, "--contract", "real-contract"])

    fixture = json.loads(output.read_text(encoding="utf-8"))
    assert fixture["panel_status"]["panel-2"] == {"data": {"status": current}}
    assert fixture["command"] == {
        "name": name,
        "installationId": "panel-2",
        "request": {"method": "PUT", "json": {"statusCode": target}},
        "response": {"status": 200},
    }
    request = capture_session.request.await_args
    assert capture_session.request.await_count == 4
    assert request.args == (
        "PUT", f"{SMART_SERVER_WS}/installation/real%20panel/status"
    )
    assert request.kwargs["json"] == {"statusCode": target}


def test_capture_stops_if_panel_is_already_in_requested_state(
    capture_session, installations_response, make_response, tmp_path, capsys
):
    capture_session.request.side_effect = [
        installations_response,
        make_response(payload={"data": {"status": "DA"}}),
    ]
    output = tmp_path / "captured.json"

    with pytest.raises(SystemExit) as error:
        create_fixtures.main(["PT", "--command", "disarm", "--output", str(output)])

    assert error.value.code == 1
    assert "already disarmed" in capsys.readouterr().err
    assert capture_session.request.await_count == 2
    assert not output.exists()


def test_capture_leaves_no_fixture_when_a_request_fails(
    capture_session, make_response, tmp_path, capsys
):
    capture_session.request.return_value = make_response(status=503)
    output = tmp_path / "captured.json"

    with pytest.raises(SystemExit) as error:
        create_fixtures.main(["PT", "--output", str(output)])

    assert error.value.code == 1
    assert "Prosegur request failed" in capsys.readouterr().err
    assert not output.exists()


def test_capture_preserves_existing_file(tmp_path, monkeypatch):
    prompt = Mock()
    monkeypatch.setattr("builtins.input", prompt)
    output = tmp_path / "captured.json"
    output.write_text("existing fixture\n", encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        create_fixtures.main(["PT", "--output", str(output)])

    assert error.value.code == 1
    assert output.read_text(encoding="utf-8") == "existing fixture\n"
    prompt.assert_not_called()
