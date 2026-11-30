"""Tests for `--description-file` on `orgs create` and `orgs update`.

The option exists because Markdown does not survive a shell argument, so the
assertions are on the request body the SDK sends: what matters is that the
file's text arrives unchanged, not that the command exits 0.

Mocks the wire layer, like `test_orgs.py`, so the real CLI → `yertle.orgs` →
`yertle_client` path runs. The response is the captured `/orgs/{id}` payload.
"""

from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner
from yertle_client.models import OrganizationResponse
from yertle_client.types import UNSET

from tests._orgs import CAPTURED_DETAIL, ORG_ID
from tests._output import plain
from yertle.cli.main import app

runner = CliRunner()

pytestmark = pytest.mark.usefixtures("token")

_CREATE = "yertle.orgs.create_organization_orgs_post.sync"
_UPDATE = "yertle.orgs.update_organization_orgs_org_id_patch.sync"

# Everything a shell would mangle inside double quotes, plus the whitespace a
# careless reader would: a leading indent, an internal blank line.
MARKDOWN = (
    "  # Billing\n"
    "\n"
    "Runs `make deploy` with $HOME and ${VAR} set.\n"
    "\n"
    "    indented code\n"
    "\n"
    "**bold**, a \"quote\", an 'apostrophe', a back\\slash and a ü."
)


@pytest.fixture
def create():
    with patch("yertle._client.get_client", return_value=object()), patch(_CREATE) as sync:
        sync.return_value = OrganizationResponse.from_dict(CAPTURED_DETAIL)
        yield sync


@pytest.fixture
def update():
    with patch("yertle._client.get_client", return_value=object()), patch(_UPDATE) as sync:
        sync.return_value = OrganizationResponse.from_dict(CAPTURED_DETAIL)
        yield sync


def _file(tmp_path: Path, content: str) -> str:
    path = tmp_path / "description.md"
    path.write_bytes(content.encode("utf-8"))
    return str(path)


def _sent(sync) -> object:
    return sync.call_args.kwargs["body"].description


def test_create_reads_the_description_from_a_file(create, tmp_path: Path) -> None:
    path = _file(tmp_path, MARKDOWN)
    result = runner.invoke(app, ["orgs", "create", "Acme", "--description-file", path])
    assert result.exit_code == 0, result.output
    assert _sent(create) == MARKDOWN


def test_update_reads_the_description_from_a_file(update, tmp_path: Path) -> None:
    path = _file(tmp_path, MARKDOWN)
    result = runner.invoke(app, ["orgs", "update", ORG_ID, "--description-file", path])
    assert result.exit_code == 0, result.output
    body = update.call_args.kwargs["body"]
    assert body.description == MARKDOWN
    assert body.name is UNSET, "a description from a file must not touch the name"
    assert "description changed" in result.output


@pytest.mark.parametrize("command", [["create", "Acme"], ["update", ORG_ID]])
def test_a_dash_reads_stdin(create, update, command: list[str]) -> None:
    result = runner.invoke(
        app, ["orgs", *command, "--description-file", "-"], input=MARKDOWN.encode("utf-8")
    )
    assert result.exit_code == 0, result.output
    sync = create if command[0] == "create" else update
    assert _sent(sync) == MARKDOWN


def test_the_short_flag_is_gh_s(create, tmp_path: Path) -> None:
    result = runner.invoke(app, ["orgs", "create", "Acme", "-F", _file(tmp_path, "Short.")])
    assert result.exit_code == 0, result.output
    assert _sent(create) == "Short."


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("One line.\n", "One line."),
        ("Windows.\r\n", "Windows."),
        ("Several.\n\n\n", "Several."),
        # Only newlines go: trailing spaces are a Markdown line break.
        ("Hard break.  \n", "Hard break.  "),
        ("\n  Leading blank line and indent stay.\n", "\n  Leading blank line and indent stay."),
        ("a\r\nb\n", "a\r\nb"),
    ],
)
def test_only_trailing_newlines_are_stripped(
    update, tmp_path: Path, content: str, expected: str
) -> None:
    """An editor's final newline is not part of the description; the rest is."""
    path = _file(tmp_path, content)
    result = runner.invoke(app, ["orgs", "update", ORG_ID, "--description-file", path])
    assert result.exit_code == 0, result.output
    assert _sent(update) == expected


@pytest.mark.parametrize("content", ["", "\n"])
def test_an_empty_file_clears_the_description_on_update(
    update, tmp_path: Path, content: str
) -> None:
    """Like `--description ''`: an empty string is sent, the field is not omitted."""
    path = _file(tmp_path, content)
    result = runner.invoke(app, ["orgs", "update", ORG_ID, "--description-file", path])
    assert result.exit_code == 0, result.output
    assert _sent(update) == ""
    assert _sent(update) is not UNSET


def test_empty_stdin_clears_the_description_on_update(update) -> None:
    result = runner.invoke(app, ["orgs", "update", ORG_ID, "--description-file", "-"], input=b"")
    assert result.exit_code == 0, result.output
    assert _sent(update) == ""


def test_an_empty_file_creates_with_an_empty_description(create, tmp_path: Path) -> None:
    path = _file(tmp_path, "")
    result = runner.invoke(app, ["orgs", "create", "Acme", "--description-file", path])
    assert result.exit_code == 0, result.output
    assert _sent(create) == ""


@pytest.mark.parametrize("command", [["create", "Acme"], ["update", ORG_ID]])
@pytest.mark.parametrize("inline", ["Inline.", ""])
def test_both_options_together_is_an_error(
    create, update, tmp_path: Path, command: list[str], inline: str
) -> None:
    """Even `--description ''`: it is a value, so there are still two of them."""
    path = _file(tmp_path, "From a file.")
    result = runner.invoke(
        app, ["orgs", *command, "--description", inline, "--description-file", path]
    )
    assert result.exit_code == 1
    assert "Pass --description or --description-file, not both." in result.output
    create.assert_not_called()
    update.assert_not_called()


@pytest.mark.parametrize("command", [["create", "Acme"], ["update", ORG_ID]])
def test_a_missing_file_is_a_sentence(create, update, tmp_path: Path, command: list[str]) -> None:
    path = str(tmp_path / "nope.md")
    result = runner.invoke(app, ["orgs", *command, "--description-file", path])
    assert result.exit_code == 1
    assert f"Cannot read --description-file {path}: No such file or directory" in result.output
    assert "Traceback" not in result.output
    assert result.exception is None or isinstance(result.exception, SystemExit)
    create.assert_not_called()
    update.assert_not_called()


def test_a_directory_is_a_sentence(update, tmp_path: Path) -> None:
    result = runner.invoke(app, ["orgs", "update", ORG_ID, "--description-file", str(tmp_path)])
    assert result.exit_code == 1
    assert "Cannot read --description-file" in result.output
    assert isinstance(result.exception, SystemExit)
    update.assert_not_called()


def test_a_file_that_is_not_utf8_is_a_sentence(update, tmp_path: Path) -> None:
    path = tmp_path / "latin1.md"
    path.write_bytes("café".encode("latin-1"))
    result = runner.invoke(app, ["orgs", "update", ORG_ID, "--description-file", str(path)])
    assert result.exit_code == 1
    assert "it is not UTF-8 text" in result.output
    assert isinstance(result.exception, SystemExit)
    update.assert_not_called()


def test_update_with_nothing_names_the_new_option(update) -> None:
    result = runner.invoke(app, ["orgs", "update", ORG_ID])
    assert result.exit_code == 1
    assert "Nothing to change" in result.output
    assert "--description-file" in result.output
    update.assert_not_called()


@pytest.mark.parametrize("verb", ["create", "update"])
def test_help_shows_the_option(verb: str) -> None:
    text = plain(runner.invoke(app, ["orgs", verb, "--help"]).output)
    assert "--description-file" in text
    assert "'-' reads stdin" in text
