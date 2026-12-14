"""Text a user stored is printed as written, never read as Rich console markup.

Rich parses `[word]` in a printed string as a style tag, so before
yertle-python#83 a title or description holding square brackets was misread:
`[draft]` was dropped, a stray `[/draft]` raised `MarkupError`, and
`[link=…]` became a live terminal hyperlink.

The node document is the prod capture `tree_document_rich.json` with only its
title and description replaced. The pull requests, branches and hierarchy
entries are built by hand from the generated models, as in `test_prs.py` and
`test_branches.py`: no captured payload for those exists in this repo yet.
"""

import datetime
import io
import json
from collections.abc import Iterator
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from rich.console import Console
from typer.testing import CliRunner
from yertle_client.models import (
    BranchListResponse,
    BranchResponse,
    CreatePRResponse,
    HierarchyEntryResponse,
    ListPRResponse,
    MessageResponse,
    NodeState,
    NodeTreeDocument,
    PRDetailResponse,
    PullRequestResponse,
)

from tests._output import plain
from tests._public_api import location
from yertle.cli._diff import diff_states, render_diff
from yertle.cli._render import Column, Format, fields, render
from yertle.cli.main import app

runner = CliRunner()

pytestmark = pytest.mark.usefixtures("token")

ORG = "f586beac-7039-4f0c-9681-fd36293f071f"
NODE = "09b27471-7aa2-4ff2-8f4e-ca62941f06df"
LOCATE = "yertle.nodes.locate_node_nodes_node_id_get.sync"
_FIXTURES = Path(__file__).parent.parent / "fixtures"

# Each of the three misreadings: dropped, MarkupError, live hyperlink.
BRACKETS = "[draft] [/draft] [link=https://example.com]x[/link]"
TITLE = f"Plan {BRACKETS}"
DESCRIPTION = f"Status: [draft] plan\nclosing [/draft] tag\n{BRACKETS}"

# The escape sequence that opens a terminal hyperlink.
_HYPERLINK = "\x1b]8;"


@pytest.fixture(autouse=True)
def _located() -> Iterator[MagicMock]:  # pyright: ignore[reportUnusedFunction]
    with patch(LOCATE, return_value=location(NODE, ORG)) as sync:
        yield sync


@pytest.fixture(autouse=True)
def _wide(monkeypatch: pytest.MonkeyPatch) -> None:  # pyright: ignore[reportUnusedFunction]
    """Wide enough that no table wraps the strings being looked for."""
    monkeypatch.setenv("COLUMNS", "300")


@pytest.fixture(autouse=True)
def _client() -> Iterator[MagicMock]:  # pyright: ignore[reportUnusedFunction]
    with patch("yertle._client.get_client", return_value=object()) as get_client:
        yield get_client


def _doc() -> NodeTreeDocument:
    raw = json.loads((_FIXTURES / "tree_document_rich.json").read_text())
    raw["state"]["node"] |= {"title": TITLE, "description": DESCRIPTION}
    return NodeTreeDocument.from_dict(raw)


def _pr() -> PullRequestResponse:
    """Hand-built, not captured."""
    now = datetime.datetime(2026, 10, 16, tzinfo=datetime.UTC)
    return PullRequestResponse(
        id="pr-1",
        node_id=NODE,
        number=1,
        title=TITLE,
        description=DESCRIPTION,
        source_branch="feat/[draft]",
        target_branch="main",
        source_commit="aaaa",
        target_commit="bbbb",
        status="open",
        is_draft=False,
        author="someone",
        author_email="a[/b]@example.com",
        created_at=now,
        updated_at=now,
    )


def _on_terminal(terminal: io.StringIO, *args: str) -> str:
    with redirect_stdout(terminal):
        app(list(args), standalone_mode=False)
    return terminal.getvalue()


# --- the two commands in the issue -------------------------------------------


def test_nodes_show_prints_brackets_when_piped() -> None:
    with patch("yertle.nodes._tree_document.sync", return_value=_doc()):
        result = runner.invoke(app, ["nodes", "show", NODE])
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0] == TITLE
    # The stored description, byte for byte, with a blank line before it.
    assert lines[2:6] == ["", *DESCRIPTION.splitlines()]


def test_nodes_show_prints_brackets_in_a_terminal(terminal: io.StringIO) -> None:
    with patch("yertle.nodes._tree_document.sync", return_value=_doc()):
        out = _on_terminal(terminal, "nodes", "show", NODE)
    assert _HYPERLINK not in out
    text = plain(out)
    assert TITLE in text
    assert "Status: [draft] plan closing [/draft] tag" in text


def test_prs_show_prints_brackets_when_piped() -> None:
    with patch("yertle.prs._get.sync", return_value=PRDetailResponse(pr=_pr())):
        result = runner.invoke(app, ["prs", "show", NODE, "1"])
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0] == f"#1 {TITLE}"
    assert lines[1] == "open · feat/[draft] → main"
    assert lines[2:6] == ["", *DESCRIPTION.splitlines()]
    assert "a[/b]@example.com" in result.output


def test_prs_show_prints_brackets_in_a_terminal(terminal: io.StringIO) -> None:
    with patch("yertle.prs._get.sync", return_value=PRDetailResponse(pr=_pr())):
        out = _on_terminal(terminal, "prs", "show", NODE, "1")
    assert _HYPERLINK not in out
    text = plain(out)
    assert f"#1 {TITLE}" in text
    assert "Status: [draft] plan closing [/draft] tag" in text


# --- every other place stored text reaches a Rich console ---------------------


def test_prs_list_create_and_close_print_brackets() -> None:
    pr = _pr()
    with patch("yertle.prs._list.sync", return_value=ListPRResponse(prs=[pr], total_count=1)):
        listed = runner.invoke(app, ["prs", "list", NODE])
    assert listed.exit_code == 0, listed.output
    assert f"1 {TITLE} open feat/[draft] → main a[/b]@example.com" in plain(listed.output)

    with patch("yertle.prs._create.sync", return_value=CreatePRResponse(pr=pr)):
        created = runner.invoke(
            app, ["prs", "create", NODE, TITLE, "--source", "feat/[draft]"], terminal_width=300
        )
    assert created.exit_code == 0, created.output
    assert f"Opened #1 {TITLE}" in created.output
    assert "feat/[draft] → main" in created.output

    with patch("yertle.prs._close.sync", return_value=PRDetailResponse(pr=pr)):
        closed = runner.invoke(app, ["prs", "close", NODE, "1"])
    assert closed.exit_code == 0, closed.output
    assert f"Closed #1 {TITLE}" in closed.output


def test_nodes_tree_prints_brackets() -> None:
    """Hand-built entries: the captured hierarchy has no title worth escaping."""
    entries = [
        HierarchyEntryResponse(
            path="/",
            depth=0,
            is_directory=False,
            node_id=NODE,
            title=TITLE,
            org_id=org,
            org_name=name,
        )
        for org, name in ((ORG, "Org [one]"), ("0" * 36, "Org [/two]"))
    ]
    with patch("yertle.nodes.tree", return_value=entries):
        result = runner.invoke(app, ["nodes", "tree"])
    assert result.exit_code == 0, result.output
    text = plain(result.output)
    assert text.count(TITLE) == 2
    assert "Org [one]" in text
    assert "Org [/two]" in text


_BRANCHES = "yertle.branches.list_branches_orgs_org_id_nodes_node_id_branches_get.sync"
_CREATE_BRANCH = "yertle.branches.create_branch_orgs_org_id_nodes_node_id_branches_post.sync"
_DELETE_BRANCH = (
    "yertle.branches.delete_branch_orgs_org_id_nodes_node_id_branches_branch_name_delete.sync"
)


def _branch() -> BranchResponse:
    """Hand-built, not captured."""
    now = datetime.datetime(2026, 10, 16, tzinfo=datetime.UTC)
    return BranchResponse(
        name="feat/[draft]",
        node_id=NODE,
        head_commit="c" * 40,
        created_by="someone",
        created_at=now,
        updated_at=now,
        base_branch="[/main]",
        head_commit_message=f"Subject {BRACKETS}",
    )


def test_branches_print_brackets() -> None:
    with patch(_BRANCHES, return_value=BranchListResponse(branches=[_branch()], total=1)):
        listed = runner.invoke(app, ["branches", "list", NODE])
    assert listed.exit_code == 0, listed.output
    assert f"feat/[draft] cccccccc [/main] Subject {BRACKETS}" in plain(listed.output)

    with patch(_CREATE_BRANCH, return_value=_branch()):
        created = runner.invoke(
            app, ["branches", "create", NODE, "feat/[draft]", "--base", "[/main]"]
        )
    assert created.exit_code == 0, created.output
    assert "Created branch feat/[draft] from [/main]" in created.output

    message = "Branch 'feat/[/draft]' deleted"
    with patch(_DELETE_BRANCH, return_value=MessageResponse(message=message)):
        deleted = runner.invoke(app, ["branches", "delete", NODE, "feat/[/draft]"])
    assert deleted.exit_code == 0, deleted.output
    assert message in deleted.output


def test_render_prints_a_cell_and_a_title_as_written(capsys: pytest.CaptureFixture[str]) -> None:
    render(
        [_branch()],
        fmt=Format.TABLE,
        columns=[Column[BranchResponse]("Name", lambda b: f"{b.name} {TITLE} \\")],
        title=f"On {TITLE}",
    )
    text = plain(capsys.readouterr().out)
    assert f"On {TITLE}" in text
    assert f"feat/[draft] {TITLE} \\" in text


def test_render_still_styles_a_column_that_asks_for_markup(terminal: io.StringIO) -> None:
    with redirect_stdout(terminal):
        render(
            [_branch()],
            fmt=Format.TABLE,
            columns=[
                Column[BranchResponse]("Status", lambda _: "[green]open[/green]", markup=True)
            ],
        )
    assert "\x1b[32mopen" in terminal.getvalue()


def test_fields_prints_a_value_as_written(capsys: pytest.CaptureFixture[str]) -> None:
    fields([("Author", "a[/b]@example.com"), ("Note", BRACKETS)])
    out = capsys.readouterr().out
    assert "a[/b]@example.com" in out
    assert BRACKETS in out


def test_diff_prints_a_changed_title_as_written(capsys: pytest.CaptureFixture[str]) -> None:
    before, after = _doc().state, _doc().state
    assert isinstance(before, NodeState)
    before.node.title = "Plan [/old]"
    render_diff(Console(), diff_states(before, after))
    assert f"title: Plan [/old] → {TITLE}" in plain(capsys.readouterr().out)
