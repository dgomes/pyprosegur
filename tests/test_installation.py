from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock

import pytest
from aiohttp import ClientConnectionError

import pyprosegur.installation as installation_module
from pyprosegur.auth import Auth
from pyprosegur.exceptions import BackendError, NotFound
from pyprosegur.installation import Camera, Event, Installation, Status


@pytest.fixture
def auth():
    return Mock(spec=Auth)


@pytest.fixture
def installation():
    installation = Installation("contract-2")
    installation.installationId = "panel-2"
    return installation


@pytest.fixture
def installations_payload(prosegur_fixtures):
    return prosegur_fixtures["installations"]


async def test_list_returns_contract_ids_and_descriptions(
    auth, make_response, installations_payload
):
    auth.request.return_value = make_response(payload=installations_payload)

    assert await Installation.list(auth) == [
        {"contractId": "contract-1", "description": "Installation 1"},
        {"contractId": "contract-2", "description": "Installation 2"},
    ]
    auth.request.assert_awaited_once_with("GET", "/installation")


async def test_retrieve_selects_contract_and_loads_status_and_cameras(
    auth, make_response, installations_payload
):
    auth.request.return_value = make_response(payload=installations_payload)

    installation = await Installation.retrieve(auth, "contract-2")

    assert installation.contract == "contract-2"
    assert installation.installationId == "panel-2"
    assert installation.data == installations_payload["data"][1]
    assert installation.status is Status.PARTIALLY
    assert installation.cameras == [
        Camera("device-2-2", "Camera 2"),
        Camera("device-2-3", "Camera 3"),
    ]
    auth.request.assert_awaited_once_with("GET", "/installation")


async def test_retrieve_raises_when_contract_is_missing(
    auth, make_response, installations_payload
):
    auth.request.return_value = make_response(payload=installations_payload)

    with pytest.raises(NotFound, match="Contract missing not found"):
        await Installation.retrieve(auth, "missing")


@pytest.mark.parametrize(
    ("lookup", "args"),
    [(Installation.list, ()), (Installation.retrieve, ("contract-1",))],
    ids=["list", "retrieve"],
)
class TestInstallationLookupErrors:
    async def test_reports_backend_result_error(
        self, auth, make_response, lookup, args
    ):
        auth.request.return_value = make_response(
            payload={"result": {"code": 503, "message": "Unavailable"}}
        )

        with pytest.raises(BackendError, match="Unavailable"):
            await lookup(auth, *args)

    async def test_wraps_connection_error(self, auth, lookup, args):
        error = ClientConnectionError("connection lost")
        auth.request.side_effect = error

        with pytest.raises(BackendError) as caught:
            await lookup(auth, *args)

        assert caught.value.__cause__ is error


def test_unknown_status_code_is_rejected():
    with pytest.raises(NotImplementedError, match="unknown"):
        Status.from_str("unknown")


@pytest.mark.parametrize(
    ("command", "target", "code"),
    [
        ("arm", Status.ARMED, "AT"),
        ("arm_partially", Status.PARTIALLY, "AP"),
        ("disarm", Status.DISARMED, "DA"),
    ],
)
@pytest.mark.parametrize("already_at_target", [False, True])
async def test_alarm_command_sends_update_only_when_status_differs(
    auth, installation, make_response, command, target, code, already_at_target
):
    installation._status = target if already_at_target else Status.ERROR
    auth.request.return_value = make_response()

    assert await getattr(installation, command)(auth) is True

    if already_at_target:
        auth.request.assert_not_awaited()
    else:
        auth.request.assert_awaited_once_with(
            "PUT", "/installation/panel-2/status", json={"statusCode": code}
        )


@pytest.mark.parametrize(
    ("payload", "expected_status"),
    [
        ({"data": {"status": "DA"}}, Status.DISARMED),
        ({"data": {}}, Status.ERROR),
        ({}, Status.ERROR),
    ],
)
async def test_panel_status_updates_local_status(
    auth, installation, make_response, payload, expected_status
):
    installation._status = Status.ARMED
    auth.request.return_value = make_response(payload=payload)

    assert await installation.panel_status(auth) == payload
    assert installation.status is expected_status
    auth.request.assert_awaited_once_with("GET", "/installation/panel-2/panel-status")


@pytest.mark.parametrize(
    ("options", "expected_timestamp"),
    [
        ({}, 1_704_067_200_000),
        ({"delta": timedelta(hours=2)}, 1_704_146_400_000),
    ],
    ids=["default-window", "custom-window"],
)
async def test_activity_requests_events_since_cutoff(
    auth, installation, make_response, monkeypatch, options, expected_timestamp
):
    clock = Mock(wraps=datetime)
    clock.now.return_value = datetime(2024, 1, 2, tzinfo=timezone.utc)
    monkeypatch.setattr(installation_module, "datetime", clock)
    payload = {"data": []}
    auth.request.return_value = make_response(payload=payload)

    assert await installation.activity(auth, **options) == payload

    auth.request.assert_awaited_once_with(
        "GET", f"/event/installation/panel-2/less?limitDate?{expected_timestamp}"
    )


@pytest.mark.parametrize(
    ("description", "actor"), [("Armed by Alex", "Alex"), ("Armed", None)]
)
async def test_last_event_selects_latest_event_from_unsorted_history(
    auth, installation, monkeypatch, description, actor
):
    latest = 1_704_067_200_123
    activity = AsyncMock(
        return_value={
            "data": [
                {
                    "creationDate": latest - 1000,
                    "id": "older",
                    "operation": "DA",
                    "description": "Disarmed by Sam",
                },
                {
                    "creationDate": latest,
                    "id": "latest",
                    "operation": "AT",
                    "description": description,
                },
            ]
        }
    )
    monkeypatch.setattr(installation, "activity", activity)

    assert await installation.last_event(auth) == Event(
        ts=datetime.fromtimestamp(latest / 1000),
        id="latest",
        operation=Status.ARMED,
        by=actor,
    )
    activity.assert_awaited_once_with(auth)


@pytest.mark.parametrize("payload", [{}, {"data": []}])
async def test_last_event_returns_none_when_history_is_empty(
    auth, installation, make_response, payload
):
    auth.request.return_value = make_response(payload=payload)

    assert await installation.last_event(auth) is None


@pytest.mark.parametrize("save_to_disk", [False, True], ids=["bytes", "file"])
async def test_get_image_reads_camera_bytes(
    auth, installation, make_response, tmp_path, monkeypatch, save_to_disk
):
    monkeypatch.chdir(tmp_path)
    image = b"\xff\xd8image\xff\xd9"
    auth.request.return_value = make_response(body=image)

    result = await installation.get_image(auth, "camera-1", save_to_disk=save_to_disk)

    auth.request.assert_awaited_once_with("GET", "/image/device/camera-1/last")
    image_file = tmp_path / "camera-1.jpg"
    if save_to_disk:
        assert result is None
        assert image_file.read_bytes() == image
    else:
        assert result == image
        assert not image_file.exists()


async def test_request_image_sends_camera_id(auth, installation, make_response):
    payload = {"result": {"code": 200}}
    auth.request.return_value = make_response(payload=payload)

    assert await installation.request_image(auth, "camera-1") == payload

    auth.request.assert_awaited_once_with(
        "POST", "/installation/panel-2/images", json=["camera-1"]
    )
