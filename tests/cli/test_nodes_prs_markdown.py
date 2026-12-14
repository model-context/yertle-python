"""Node and pull request descriptions are Markdown, like an org's.

Rendered in a terminal; the stored text when piped or as JSON. The same
description and the same expectations as `test_orgs_markdown.py`, so the
three fields cannot come to render differently.

The node document is the prod capture `tree_document_rich.json` with only its
description replaced. The pull request is built by hand from the generated
model, as in `test_prs.py`: no captured PR payload exists in this repo yet.
"""

import datetime
import io
import json
from collections.abc import Iterator
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner
from yertle_client.models import NodeTreeDocument, PRDetailResponse, PullRequestResponse

from tests._public_api import location
from tests.cli.test_orgs_markdown import (
    DESCRIPTION,
    _assert_rendered,  # pyright: ignore[reportPrivateUsage]
)
from yertle.cli.main import app

runner = CliRunner()

pytestmark = pytest.mark.usefixtures("token")

ORG = "f586beac-7039-4f0c-9681-fd36293f071f"
NODE = "09b27471-7aa2-4ff2-8f4e-ca62941f06df"
_FIXTURES = Path(__file__).parent.parent / "fixtures"


@pytest.fixture(autouse=True)
def _backend() -> Iterator[MagicMock]:  # pyright: ignore[reportUnusedFunction]
    """A node with the description, and one pull request on it with the same."""
    raw = json.loads((_FIXTURES / "tree_document_rich.json").read_text())
    raw["state"]["node"]["description"] = DESCRIPTION
    now = datetime.datetime(2026, 10, 16, tzinfo=datetime.UTC)
    pr = PullRequestResponse(
        id="pr-1",
        node_id=NODE,
        number=1,
        title="Add the payments subtree",
        description=DESCRIPTION,
        source_branch="feature-x",
        target_branch="main",
        source_commit="aaaa",
        target_commit="bbbb",
        status="open",
        is_draft=False,
        author="someone",
        created_at=now,
        updated_at=now,
    )
    with (
        patch("yertle._client.get_client", return_value=object()),
        patch("yertle.nodes.locate_node_nodes_node_id_get.sync", return_value=location(NODE, ORG)),
        patch("yertle.nodes._tree_document.sync", return_value=NodeTreeDocument.from_dict(raw)),
        patch("yertle.prs._get.sync", return_value=PRDetailResponse(pr=pr)) as get_pr,
    ):
        yield get_pr


SHOW = [["nodes", "show", NODE], ["prs", "show", NODE, "1"]]


@pytest.mark.parametrize("command", SHOW)
def test_show_prints_the_stored_description_when_piped(command: list[str]) -> None:
    result = runner.invoke(app, command)
    assert result.exit_code == 0, result.output
    # After the two header lines: a blank line, the stored text, a blank line.
    after_header = result.output.split("\n", 2)[2]
    assert after_header.startswith(f"\n{DESCRIPTION}\n\n")


def test_show_json_carries_the_stored_description() -> None:
    node = runner.invoke(app, ["nodes", "show", NODE, "--format", "json"])
    assert json.loads(node.output)["state"]["node"]["description"] == DESCRIPTION
    pr = runner.invoke(app, ["prs", "show", NODE, "1", "--format", "json"])
    assert json.loads(pr.output)["description"] == DESCRIPTION


@pytest.mark.parametrize("command", SHOW)
def test_show_renders_the_description_in_a_terminal(
    terminal: io.StringIO, command: list[str]
) -> None:
    with redirect_stdout(terminal):
        app(command, standalone_mode=False)
    out = terminal.getvalue()
    _assert_rendered(out)
    # One blank line either side of the description, as when it is piped.
    lines = [line.rstrip() for line in out.splitlines()]
    assert lines[2:4] == ["", "The \x1b[1mplatform\x1b[0m org. [draft]"]
    last = next(i for i, line in enumerate(lines) if "https://docs.yertle.com" in line)
    assert lines[last + 1] == ""
    assert lines[last + 2] != ""
