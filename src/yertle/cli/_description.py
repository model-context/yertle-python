"""`--description-file`: take a description from a file or stdin.

Descriptions are Markdown, and multi-line Markdown does not survive a shell
argument: backticks run commands, `$name` expands, and newlines need quoting
that differs by shell. `--description-file` sidesteps all of it, the way
`gh --body-file` does:

    yertle orgs update <id> --description-file NOTES.md
    yertle orgs update <id> --description-file - <<'EOF'
    Runs on `main`. Costs $5 a month.
    EOF

A command that takes a description declares both options and asks
`resolve_description()` which one was used, so the rules (one or the other,
`-` for stdin, what an unreadable file says) are written once.
"""

import sys
from pathlib import Path
from typing import Annotated

import typer

from yertle.cli._errors import die

STDIN = "-"

DescriptionFileOption = Annotated[
    str | None,
    typer.Option(
        "--description-file",
        "-F",
        metavar="PATH",
        help="Read the description from a file; '-' reads stdin.",
    ),
]


def resolve_description(description: str | None, description_file: str | None) -> str | None:
    """Return the description the user gave, or None if they gave neither option.

    None and "" stay distinct on purpose: an empty file, like
    `--description ''`, is a value (it clears the description on an update),
    while passing neither option leaves the description alone.
    """
    if description_file is None:
        return description
    if description is not None:
        die("Pass --description or --description-file, not both.")
    return _read(description_file).rstrip("\r\n")


def _read(source: str) -> str:
    """Read a description as UTF-8, exiting with a sentence if that fails.

    Bytes are read and decoded here, rather than opening in text mode, so
    nothing but the decode touches the content: text mode would rewrite line
    endings and use the locale's encoding, which is not UTF-8 everywhere.
    """
    name = "stdin" if source == STDIN else source
    try:
        raw = sys.stdin.buffer.read() if source == STDIN else Path(source).read_bytes()
        return raw.decode("utf-8")
    except OSError as exc:
        die(f"Cannot read --description-file {name}: {exc.strerror or exc}")
    except UnicodeDecodeError:
        die(f"Cannot read --description-file {name}: it is not UTF-8 text.")


__all__ = ["DescriptionFileOption", "resolve_description"]
