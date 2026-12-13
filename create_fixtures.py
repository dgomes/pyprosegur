"""Capture anonymized pytest fixtures from a Prosegur account."""

import argparse
import asyncio
import json
import logging
from getpass import getpass
from pathlib import Path
from urllib.parse import quote

from aiohttp import ClientError, ClientSession, ClientTimeout

from pyprosegur.auth import Auth, COUNTRY
from pyprosegur.exceptions import BackendError, ProsegurException
from pyprosegur.installation import Installation, Status

FIXTURE_DIR = Path(__file__).resolve().parent / "tests" / "fixtures"
STATUS_CODES = {status.value for status in Status}
COMMANDS = {"arm": Installation.arm, "disarm": Installation.disarm}


class CaptureError(Exception):
    """A fixture could not be captured for the selected operation."""


class CaptureAuth(Auth):
    """Record the fields used to replay a panel command."""

    command = None

    async def request(self, method, path, **kwargs):
        response = await super().request(method, path, **kwargs)
        if method == "PUT":
            self.command = {
                "request": {
                    "method": method,
                    "json": {"statusCode": kwargs["json"]["statusCode"]},
                },
                "response": {"status": response.status},
            }
        return response


def fixture_status(value):
    """Keep recognized status codes and replace other values."""
    return value if isinstance(value, str) and value in STATUS_CODES else "unknown"


def select_installation(installations, contract):
    if contract is None:
        if len(installations) != 1:
            raise CaptureError("Specify --contract to select an installation.")
        return installations[0]

    matches = [
        install for install in installations if str(install["contractId"]) == contract
    ]
    if len(matches) != 1:
        raise CaptureError("The contract does not identify a single installation.")
    return matches[0]


async def capture_fixtures(username, password, country, *, command=None, contract=None):
    """Capture installation responses and an optional panel command."""
    fixtures = {
        "installations": {"result": {"code": 200}, "data": []},
        "panel_status": {},
    }

    async with ClientSession(timeout=ClientTimeout(total=30)) as session:
        auth = CaptureAuth(session, username, password, country)
        response = await auth.request("GET", "/installation")
        payload = await response.json()
        if payload["result"]["code"] != 200:
            raise BackendError("Installation lookup failed")
        if not isinstance(payload["data"], list):
            raise ValueError("Expected a list of installations")

        installations = payload["data"]
        selected = select_installation(installations, contract) if command else None
        for number, installation in enumerate(installations, start=1):
            panel_id = f"panel-{number}"
            detectors = []
            for index, detector in enumerate(installation["detectors"], start=1):
                kind = "Camera" if detector["type"] == "Camera" else "Sensor"
                detectors.append(
                    {
                        "id": f"device-{number}-{index}",
                        "type": kind,
                        "description": f"{kind} {index}",
                    }
                )

            fixtures["installations"]["data"].append(
                {
                    "contractId": f"contract-{number}",
                    "installationId": panel_id,
                    "description": f"Installation {number}",
                    "status": fixture_status(installation["status"]),
                    "detectors": detectors,
                }
            )

            original_id = quote(str(installation["installationId"]), safe="")
            if installation is selected:
                command_panel = Installation(installation["contractId"])
                command_panel.installationId = original_id
                command_panel_id = panel_id
                panel = await command_panel.panel_status(auth)
            else:
                response = await auth.request(
                    "GET", f"/installation/{original_id}/panel-status"
                )
                panel = await response.json()
            panel_fixture = {}
            if "data" in panel:
                status_data = panel["data"]
                panel_data = {}
                if isinstance(status_data, dict) and "status" in status_data:
                    panel_data["status"] = fixture_status(status_data["status"])
                panel_fixture["data"] = panel_data
            fixtures["panel_status"][panel_id] = panel_fixture

        if command:
            await COMMANDS[command](command_panel, auth)
            if auth.command is None:
                state = command_panel.status.name.lower()
                raise CaptureError(f"The panel is already {state}.")
            fixtures["command"] = {
                "name": command,
                "installationId": command_panel_id,
                **auth.command,
            }

    return fixtures


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("country", type=str.upper, choices=sorted(COUNTRY))
    parser.add_argument(
        "--command",
        choices=COMMANDS,
        help="send a live arm or disarm command and record its response",
    )
    parser.add_argument(
        "--contract", help="Prosegur contract ID to use when capturing a command"
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="new JSON file to write (defaults to tests/fixtures/)",
    )
    args = parser.parse_args(argv)
    if args.contract is not None and args.command is None:
        parser.error("--contract requires --command")
    if args.output is None:
        args.output = FIXTURE_DIR / f"prosegur-{args.command or 'fixtures'}.json"
    if args.output.exists():
        parser.exit(1, f"Output file already exists: {args.output}\n")

    try:
        username = input("Prosegur username: ")
        password = getpass("Prosegur password: ")
    except (EOFError, KeyboardInterrupt):
        parser.exit(1, "\nFixture capture canceled.\n")

    try:
        output = args.output.open("x", encoding="utf-8")
    except OSError as error:
        parser.exit(1, f"Could not open {args.output}: {error.strerror}\n")

    # The library can log request headers and raw API responses.
    loggers = [
        logging.getLogger(module)
        for module in ("pyprosegur.auth", "pyprosegur.installation")
    ]
    disabled = [logger.disabled for logger in loggers]
    for logger in loggers:
        logger.disabled = True

    saved = False
    try:
        with output:
            fixtures = asyncio.run(
                capture_fixtures(
                    username,
                    password,
                    args.country,
                    command=args.command,
                    contract=args.contract,
                )
            )
            json.dump(fixtures, output, indent=2)
            output.write("\n")
        saved = True
    except CaptureError as error:
        parser.exit(1, f"{error}\n")
    except (ClientError, ConnectionError, TimeoutError, ProsegurException):
        parser.exit(
            1, "Prosegur request failed. Check your credentials and connection.\n"
        )
    except (KeyError, TypeError, ValueError, NotImplementedError):
        parser.exit(1, "Prosegur returned an unexpected response.\n")
    except KeyboardInterrupt:
        parser.exit(1, "\nFixture capture canceled.\n")
    except OSError as error:
        parser.exit(1, f"Could not write {args.output}: {error.strerror}\n")
    finally:
        for logger, was_disabled in zip(loggers, disabled):
            logger.disabled = was_disabled
        if not saved:
            args.output.unlink(missing_ok=True)

    print(f"Wrote fixtures to {args.output}")


if __name__ == "__main__":
    main()
