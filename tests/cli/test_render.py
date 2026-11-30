"""Tests for the shared rendering helpers."""

import io
from contextlib import redirect_stdout

import pytest

from tests._output import plain
from yertle.cli._render import fields, markdown


def test_fields_prints_nothing_for_no_rows(capsys) -> None:
    """An empty section must not emit a stray blank line."""
    fields([])
    assert capsys.readouterr().out == ""


def test_fields_aligns_values_to_the_widest_label(capsys) -> None:
    fields([("Role", "owner"), ("Invite mode", "open")])
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert lines[0].index("owner") == lines[1].index("open")


# --- `markdown` --------------------------------------------------------------

_BOLD = "\x1b[1m"
_STRIKE = "\x1b[9m"


def _shown(terminal: io.StringIO, source: str) -> str:
    """What `markdown(source)` writes to a terminal."""
    with redirect_stdout(terminal):
        markdown(source)
    return terminal.getvalue()


def _lines(output: str) -> list[str]:
    """Output lines without the padding Rich adds to each one."""
    return [line.rstrip() for line in output.splitlines()]


def test_markdown_renders_in_a_terminal(terminal: io.StringIO) -> None:
    out = _shown(terminal, "**Bold** and ~~gone~~\n\n- one\n- two\n\n[site](https://example.com)")
    assert f"{_BOLD}Bold" in out
    assert f"{_STRIKE}gone" in out
    assert "**" not in out
    assert "~~" not in out
    text = plain(out)
    assert "• one • two" in text
    # The target stays visible: nothing is hidden in an escape sequence.
    assert "site (https://example.com)" in text
    assert "\x1b]8;" not in out


@pytest.mark.parametrize(
    "source",
    [
        "inline <b>bold</b> and <u>underline</u>",
        "<script>alert(1)</script>",
        "<div>a block</div>",
        "[click](javascript:alert(1))",
        "[draft] and [bold]not markup[/bold]",
    ],
)
def test_markdown_shows_an_unsupported_construct_as_its_source(
    terminal: io.StringIO, source: str
) -> None:
    """Never dropped, never interpreted — neither as HTML nor as Rich markup."""
    out = _shown(terminal, f"**rendered**\n\n{source}")
    assert "**rendered**" not in out
    assert source in plain(out)


def test_markdown_never_drops_an_html_block(terminal: io.StringIO) -> None:
    """Rich's own parser renders nothing at all for this block."""
    out = _shown(terminal, "before\n\n<div>\nkept\n</div>\n\nafter")
    assert plain(out) == "before <div> kept </div> after"


def test_markdown_keeps_the_text_of_an_image_and_a_task_list(terminal: io.StringIO) -> None:
    """Not their exact source, but nothing is lost: no picture, no checkbox."""
    out = _shown(terminal, "![alt](https://example.com/a.png)\n\n- [ ] a task")
    assert plain(out) == "!alt (https://example.com/a.png) • [ ] a task"


def test_markdown_leaves_a_table_as_text(terminal: io.StringIO) -> None:
    out = _shown(terminal, "| a | b |\n|---|---|\n| 1 | 2 |")
    assert _lines(out) == ["| a | b | |---|---| | 1 | 2 |"]


def test_markdown_joins_single_newlines_into_one_paragraph(
    terminal: io.StringIO,
) -> None:
    """CommonMark: a paragraph break is a blank line (DESIGN.md, "The dialect")."""
    out = _shown(terminal, "Line one\nLine two\n\nNext paragraph")
    assert _lines(out) == ["Line one Line two", "", "Next paragraph"]


@pytest.mark.parametrize(
    "source",
    ["**Bold**\n\n- one\n- two\n\n[site](https://example.com)", "<b>x</b> [draft]", "a\nb"],
)
def test_markdown_is_verbatim_when_not_a_terminal(capsys, source: str) -> None:
    markdown(source)
    assert capsys.readouterr().out == f"{source}\n"


def test_markdown_stays_verbatim_when_colour_is_forced(capsys, monkeypatch) -> None:
    """`FORCE_COLOR` makes Rich call a pipe a terminal; a script still gets the text."""
    monkeypatch.setenv("FORCE_COLOR", "1")
    markdown("**Bold**")
    assert capsys.readouterr().out == "**Bold**\n"
