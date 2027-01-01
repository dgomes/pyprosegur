[![PyPI version](https://badge.fury.io/py/pyprosegur.svg)](https://badge.fury.io/py/pyprosegur)

# PyProsegur
Python library to retrieve information from [Prosegur Residential Alarms](http://www.prosegur.pt)

## Requirements
- python-backoff
- aiohttp
- aiofiles
- Click 

## Tests

From the repository root, install the test dependencies and run pytest.

```sh
python -m pip install -r requirements-test.txt
python -m pytest
```

The tests use mocked responses and run without Prosegur credentials or network access.

### Capture fixtures from your account

After installing the test dependencies, run the script with your two-letter
country code.

```sh
python create_fixtures.py PT
```

The default output is `tests/fixtures/prosegur-fixtures.json`. Use `--output`
with a new path to save another capture.

The script prompts for your username and password and reads your installations
and panel statuses through the Prosegur API. It writes JSON with synthetic
identifiers and descriptions, detector types, and recognized status codes.

The `installations` entry contains the installation list response, and
`panel_status` contains responses keyed by the synthetic panel IDs. The
[sample fixture](tests/fixtures/prosegur.json) uses the same format.

#### Capture arm and disarm

Each command below sends a live request to your panel and adds the command
name, synthetic panel ID, request payload, and HTTP response status to the JSON.
Run each command when the panel is in a state that can change. If your account
has multiple installations, add `--contract` with the intended contract ID.

```sh
python create_fixtures.py PT --command arm
python create_fixtures.py PT --command disarm
```

The command captures default to `tests/fixtures/prosegur-arm.json` and
`tests/fixtures/prosegur-disarm.json`.

Replay any saved captures offline. Pass `--prosegur-fixture` once per file.

```sh
python -m pytest tests --prosegur-fixture=tests/fixtures/prosegur-fixtures.json \
  --prosegur-fixture=tests/fixtures/prosegur-arm.json \
  --prosegur-fixture=tests/fixtures/prosegur-disarm.json
```

## Changelog

[See CHANGES.md](CHANGES.md)

## NOTES:

This project has no relationship with Prosegur (unofficial library).

The component uses the API provided by the Web Application.

Has been developed/tested in Portugal, but should also work in other countries (please open an Issue and report your success!)

## LICENCE:
Code is under MIT licence.  
