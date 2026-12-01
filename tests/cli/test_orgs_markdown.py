"""An org description is Markdown: rendered in a terminal, stored text anywhere else.

`CliRunner`'s stdout is not a terminal, so the tests that use it are the
"piped" half of the contract. The terminal half calls the app directly, under
the `terminal` fixture.
"""

import io
import json
from contextlib import redirect_stdout
from unittest.mock import patch

from typer.testing import CliRunner
from yertle_client.models import OrganizationResponse

from tests._orgs import CAPTURED_DETAIL, LIST_ORGS, ORG_ID, org_list
from tests._output import plain
from tests._public_api import ORG as PUBLIC_ORG
from tests._public_api import PublicAPI, fixture
from yertle.cli.main import app

runner = CliRunner()

_GET_ORG = "yertle.orgs.get_organization_orgs_org_id_get.sync"

DESCRIPTION = (
    "The **platform** org. [draft]\n"
    "\n"
    "- owns <b>billing</b>\n"
    "- owns auth\n"
    "\n"
    "See [the docs](https://docs.yertle.com)."
)


def _member_org() -> OrganizationResponse:
    return OrganizationResponse.from_dict({**CAPTURED_DETAIL, "description": DESCRIPTION})


def _serve_public_org(public_api: PublicAPI) -> object:
    captured = fixture("org.json")
    assert isinstance(captured, dict)
    body: object = {**captured, "description": DESCRIPTION}
    public_api.serve(f"/public/orgs/{PUBLIC_ORG}", body)
    return body


def _assert_rendered(out: str) -> None:
    assert "\x1b[1mplatform" in out
    assert "**" not in out
    text = plain(out)
    assert "The platform org. [draft]" in text
    assert "• owns <b>billing</b> • owns auth" in text
    assert "See the docs (https://docs.yertle.com)." in text


@patch(LIST_ORGS, return_value=org_list(ORG_ID))
@patch(_GET_ORG, return_value=_member_org())
@patch("yertle._client.get_client", return_value=object())
def test_orgs_show_prints_the_stored_description_when_piped(
    _get_client, _get, _list, token: str
) -> None:
    """Byte for byte what it printed before descriptions were Markdown."""
    result = runner.invoke(app, ["orgs", "show", ORG_ID])
    assert result.exit_code == 0, result.output
    assert result.output.startswith(f"Yertle\n{ORG_ID}\n\n{DESCRIPTION}\n\n  Public ID")


@patch(LIST_ORGS, return_value=org_list(ORG_ID))
@patch(_GET_ORG, return_value=_member_org())
@patch("yertle._client.get_client", return_value=object())
def test_orgs_show_json_carries_the_stored_description(
    _get_client, _get, _list, token: str
) -> None:
    result = runner.invoke(app, ["orgs", "show", ORG_ID, "--format", "json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["description"] == DESCRIPTION


@patch(LIST_ORGS, return_value=org_list(ORG_ID))
@patch(_GET_ORG, return_value=_member_org())
@patch("yertle._client.get_client", return_value=object())
def test_orgs_show_renders_the_description_in_a_terminal(
    _get_client, _get, _list, token: str, terminal: io.StringIO
) -> None:
    with redirect_stdout(terminal):
        app(["orgs", "show", ORG_ID], standalone_mode=False)
    out = terminal.getvalue()
    _assert_rendered(out)
    # One blank line either side of the description, as when it is piped.
    lines = [line.rstrip() for line in out.splitlines()]
    assert lines[2:4] == ["", "The \x1b[1mplatform\x1b[0m org. [draft]"]
    labels = next(i for i, line in enumerate(lines) if "Public ID" in line)
    assert plain(lines[labels - 2]) == "See the docs (https://docs.yertle.com)."
    assert lines[labels - 1] == ""


def test_public_orgs_show_prints_the_stored_description_when_piped(
    public_api: PublicAPI,
) -> None:
    _serve_public_org(public_api)
    result = runner.invoke(app, ["orgs", "show", PUBLIC_ORG])
    assert result.exit_code == 0, result.output
    assert result.output.startswith(
        f"Example public org\n{PUBLIC_ORG}\n\n{DESCRIPTION}\n\n  Members"
    )


def test_public_orgs_show_json_carries_the_stored_description(public_api: PublicAPI) -> None:
    body = _serve_public_org(public_api)
    result = runner.invoke(app, ["orgs", "show", PUBLIC_ORG, "--format", "json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == body


def test_public_orgs_show_renders_the_description_in_a_terminal(
    public_api: PublicAPI, terminal: io.StringIO
) -> None:
    _serve_public_org(public_api)
    with redirect_stdout(terminal):
        app(["orgs", "show", PUBLIC_ORG], standalone_mode=False)
    _assert_rendered(terminal.getvalue())
