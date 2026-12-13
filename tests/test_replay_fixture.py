import json
from unittest.mock import Mock

from pyprosegur.auth import Auth
from pyprosegur.installation import Camera, Installation


async def test_replay_prosegur_fixture(replay_fixture_path, make_response):
    fixture = json.loads(replay_fixture_path.read_text(encoding="utf-8"))
    installations = fixture["installations"]
    auth = Mock(spec=Auth)
    auth.request.return_value = make_response(payload=installations)

    assert await Installation.list(auth) == [
        {"contractId": record["contractId"], "description": record["description"]}
        for record in installations["data"]
    ]

    panels = {}
    for record in installations["data"]:
        auth.request.return_value = make_response(payload=installations)
        installation = await Installation.retrieve(auth, record["contractId"])
        panel_id = record["installationId"]
        panels[panel_id] = installation
        assert installation.installationId == panel_id
        assert installation.status.value == record["status"]
        assert installation.cameras == [
            Camera(detector["id"], detector["description"])
            for detector in record["detectors"]
            if detector["type"] == "Camera"
        ]

        payload = fixture["panel_status"][panel_id]
        auth.request.return_value = make_response(payload=payload)
        assert await installation.panel_status(auth) == payload
        status = payload.get("data", {}).get("status", "error")
        assert installation.status.value == status
        auth.request.assert_awaited_with(
            "GET", f"/installation/{panel_id}/panel-status"
        )

    if "command" in fixture:
        command = fixture["command"]
        panel_id = command["installationId"]
        request = command["request"]
        auth.request.reset_mock()
        auth.request.return_value = make_response(status=command["response"]["status"])

        assert await getattr(panels[panel_id], command["name"])(auth) is True
        auth.request.assert_awaited_once_with(
            request["method"], f"/installation/{panel_id}/status", json=request["json"]
        )
