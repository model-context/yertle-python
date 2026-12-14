"""Output rendering shared by every command.

One `--format` implementation and one table style. Each command branching on
the format string itself is exactly the near-copy duplication `make hygiene`
watches for, so the branch lives here and commands only describe their columns.
"""

import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Generic, Literal, Protocol, TypeVar, runtime_checkable

import typer
from markdown_it import MarkdownIt
from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from yertle._ids import MIN_SHORT_ID


class Format(StrEnum):
    """Output formats every data command supports."""

    TABLE = "table"
    JSON = "json"


# Shared so `--format`/`-f` reads and validates identically everywhere. As an
# enum rather than a bare string, Typer rejects an unknown value instead of
# silently falling through to the table branch.
FormatOption = Annotated[Format, typer.Option("--format", "-f", help="Output format.")]

# Group help pages list verbs but not their options, so `yertle orgs` — the
# page you land on before you know the verb — showed no sign that JSON
# output existed. Lives beside `FormatOption` so the advertisement and the
# flag cannot drift apart.
FORMAT_EPILOG = "Every data command takes --format json. Run `yertle about` for an overview."


@runtime_checkable
class WireModel(Protocol):
    """The only shape `render` needs; every generated model satisfies it."""

    def to_dict(self) -> dict[str, Any]: ...


T = TypeVar("T", bound=WireModel)


@dataclass(frozen=True, slots=True)
class Column(Generic[T]):
    """One table column: a header, and how to get its cell out of a row.

    Generic in the row type so a command declaring
    `list[Column[OrganizationResponse]]` gets its accessors type-checked
    against the model — a renamed field fails `make check` rather than at the
    user's terminal.
    """

    header: str
    value: Callable[[T], str]
    style: str | None = None
    no_wrap: bool = False
    # Counts read better right-aligned; Rich defaults every column to left.
    justify: Literal["left", "right", "center"] = "left"
    # A cell is printed as written unless its column says it is console
    # markup. Most cells hold text someone stored, and Rich reads `[draft]` in
    # a string as a style tag: it dropped the word, and a stray `[/draft]`
    # raised (yertle-python#83).
    markup: bool = False


def dump_json(data: WireModel | Sequence[WireModel]) -> None:
    """Print one model, or a sequence of them, as JSON.

    Split out from `render` because not every command's display half is a
    table — `nodes tree` draws a tree, `nodes show` draws sections — but every
    command's machine-readable half is the same. Shared here so `--format
    json` cannot drift between commands.

    A single model dumps as an object rather than a one-element array, so
    `yertle nodes show <id> --format json | jq .node.title` reads the way a
    caller expects.
    """
    payload = data.to_dict() if isinstance(data, WireModel) else [row.to_dict() for row in data]
    typer.echo(json.dumps(payload, indent=2, default=str))


def render(
    rows: Sequence[T],
    *,
    fmt: Format,
    columns: Sequence[Column[T]],
    title: str | None = None,
) -> None:
    """Print `rows` as a Rich table or as JSON.

    JSON output calls `.to_dict()` on each row — every `yertle_client` model
    provides it — so the machine-readable shape tracks the wire format rather
    than whichever subset of fields the table happens to show.
    """
    if fmt is Format.JSON:
        dump_json(rows)
        return

    table = Table(title=escape(title) if title else None)
    for column in columns:
        table.add_column(
            column.header,
            style=column.style,
            no_wrap=column.no_wrap,
            justify=column.justify,
        )
    for row in rows:
        table.add_row(
            *(column.value(row) if column.markup else Text(column.value(row)) for column in columns)
        )
    Console().print(table)


def fields(rows: Sequence[tuple[str, str]], *, indent: str = "  ") -> None:
    """Print aligned label/value pairs.

    The shape every detail view needs — `nodes show`'s tag block and `orgs
    show`'s whole body are both this. Width is measured from the labels rather
    than fixed, so a long one cannot push its value out of the column.

    Values are printed as written: they are names and emails from the API,
    and must not be read as console markup.
    """
    if not rows:
        return
    width = max(len(label) for label, _ in rows)
    console = Console()
    for label, value in rows:
        # soft_wrap: values are ids, URLs and ARNs, which Rich would otherwise
        # hard-break mid-token to fit the console.
        console.print(
            f"{indent}[bold]{escape(f'{label:<{width}}')}[/bold]  {escape(value)}", soft_wrap=True
        )


# The dialect every prose field is written in (yertle
# `docs/notes/features/markdown_text/DESIGN.md`): CommonMark plus
# strikethrough, with raw HTML and images switched off, and tables never
# switched on. An unsupported construct then stays ordinary text and prints as
# its source. Rich's own parser leaves HTML on and has nowhere to put it, so a
# `<div>` block vanished from the output entirely.
_PROSE = MarkdownIt("commonmark", {"html": False}).enable("strikethrough").disable("image")


def markdown(text: str) -> None:
    """Print a Markdown prose field: rendered in a terminal, verbatim otherwise.

    Verbatim is the contract for machine output — a pipe, a file or a test
    runner gets the stored text byte for byte, exactly what `typer.echo`
    printed before descriptions were Markdown.

    Asks the stream rather than `Console.is_terminal`, which `FORCE_COLOR`
    turns on: that variable asks for colour, and must not reflow what a script
    is reading.
    """
    if not sys.stdout.isatty():
        typer.echo(text)
        return
    # hyperlinks=False prints a link as `text (url)`. The default hides the
    # target in an escape sequence, where a terminal without link support
    # drops it and nobody can see where a link goes before following it.
    rendered = Markdown(text, hyperlinks=False)
    rendered.parsed = _PROSE.parse(text)
    # A single newline is a line break in this dialect, as on GitHub, so a
    # description typed as plain lines keeps them. markdown-it's `breaks`
    # option only changes its HTML output, so the tokens are retyped here.
    # Code never contains a soft break, and so is shown as written.
    for block in rendered.parsed:
        for token in block.children or ():
            if token.type == "softbreak":
                token.type = "hardbreak"
    Console().print(rendered)


def split_commit_message(message: str) -> tuple[str, str]:
    """Split a commit message into its subject and its body.

    The split is positional, as in git: the first line is the subject, plain
    text for one-line views, and whatever follows is the body, which is
    Markdown. The blank lines that separate the two belong to neither.
    """
    subject, _, body = message.replace("\r\n", "\n").partition("\n")
    return subject.strip(), body.strip("\n")


def short_id(value: object) -> str:
    """Abbreviate an id for a table cell, the way git abbreviates a SHA in a listing.

    Eight characters is the shortest id the backend resolves (`MIN_SHORT_ID`),
    so an org or node id shown here can be pasted straight back into a
    command. A full UUID is 36 characters, and a table with two of them
    pushed the title off an 80-column terminal. `--format json` keeps the
    whole id, for scripts.

    Not extended to stay unique, as git does: eight hex characters collide
    by chance only in an org of tens of thousands of nodes, and a collision
    is a clear "ambiguous" error rather than a wrong answer.
    """
    text = str(value) if value else ""
    return text[:MIN_SHORT_ID] if text else "—"


def display_path(path: Path) -> str:
    """Render a path with `$HOME` collapsed to `~` for compact output."""
    try:
        return f"~/{path.relative_to(Path.home())}"
    except ValueError:
        return str(path)


__all__ = [
    "FORMAT_EPILOG",
    "Column",
    "Format",
    "FormatOption",
    "WireModel",
    "display_path",
    "dump_json",
    "fields",
    "markdown",
    "render",
    "short_id",
    "split_commit_message",
]
