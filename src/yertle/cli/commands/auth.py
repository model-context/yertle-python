"""`yertle auth` — inspect authentication state."""

import typer
from rich.console import Console
from rich.markup import escape

from yertle.cli._context import ORG_ENV_VAR, explicit_node_org, resolve_org_setting
from yertle.cli._render import display_path
from yertle.shared import auth

app = typer.Typer(
    name="auth",
    help="Inspect authentication state.",
    no_args_is_help=True,
)

# Below this length a prefix+suffix reveal would expose most of the secret,
# so short values are masked entirely.
_MIN_MASKABLE_TOKEN_LEN = 16


def _mask_token(token: str) -> str:
    """Redact a token for display, keeping enough to identify which one it is.

    `yertle auth status` output is the kind of thing users paste into bug
    reports, so the full secret must never appear. Short/unexpected values are
    masked entirely rather than leaking a meaningful fraction of themselves.
    """
    if len(token) <= _MIN_MASKABLE_TOKEN_LEN:
        return "*" * len(token)
    return f"{token[:8]}…{token[-4:]}"


def _env_state(env_var: str, source: auth.Source) -> str:
    """Whether an override variable is set, for the list under the status rows.

    Three states, not two: a variable that exists but is empty is ignored by
    the resolver, and `YERTLE_TOKEN=` in a sourced env file is otherwise an
    invisible reason for "I set it and nothing changed".
    """
    if source is auth.Source.ENV:
        return "set"
    if auth.env_var_present(env_var):
        return "[yellow]set but empty (ignored)[/yellow]"
    return "[dim]not set[/dim]"


def _source_label(source: auth.Source, env_var: str, shadowed: str | None = None) -> str:
    """Human-readable provenance for one resolved key.

    Lives in the CLI rather than `shared.auth` because it is presentation:
    the resolver reports *which* source won, this decides how to name it.

    `shadowed` is the config-file value an env var displaced. Naming it is
    what turns "the URL came from the environment" into "and your saved login
    points somewhere else".
    """
    if source is auth.Source.FLAG:
        return "from --org"
    if source is auth.Source.ENV:
        label = f"from ${env_var}"
        return f"{label}, overrides config: {shadowed}" if shadowed else label
    if source is auth.Source.CONFIG:
        return f"from {display_path(auth.CONFIG_PATH)}"
    if source is auth.Source.DEFAULT:
        return "default"
    if source is auth.Source.LOOKUP:
        return "looked up from node"
    return "not set"


@app.command("status")
def status() -> None:
    """Show which credentials the CLI would use, and where they came from.

    Answers "which backend am I actually pointed at right now?" without making
    a request. Because token and API URL resolve independently, they can come
    from different sources — a config-file token paired with an env-var URL is
    exactly how a token issued by one backend ends up aimed at another, which
    otherwise only surfaces as an opaque 401.

    Exits non-zero when no token resolves, so it is usable as a scripted
    precondition check.
    """
    resolved = auth.resolve()
    console = Console()

    # Plain (unmarked) placeholder: Rich markup counts toward the f-string
    # padding width below but not the rendered width, which would misalign
    # the column.
    token_display = _mask_token(resolved.token) if resolved.token is not None else "—"
    # Org is not a credential, but it is the third answer to "what am I
    # pointed at right now?" — and the question people actually ask about it
    # is "why *that* org", which is the provenance column.
    org = resolve_org_setting()
    # Commands that take a node id answer "which org" differently: the node
    # says. Without a named org there is no value to show until a command has
    # a node to look up.
    node_org = explicit_node_org()
    node_org_value, node_org_source = (
        (node_org.value, node_org.source) if node_org else ("—", auth.Source.LOOKUP)
    )
    # The shadowed token is a secret too, and gets the same masking.
    shadowed_token = _mask_token(resolved.shadowed_token) if resolved.shadowed_token else None
    rows = [
        (
            "API URL",
            resolved.api_url,
            _source_label(resolved.api_url_source, auth.API_URL_ENV_VAR, resolved.shadowed_api_url),
        ),
        (
            "Token",
            token_display,
            _source_label(resolved.token_source, auth.TOKEN_ENV_VAR, shadowed_token),
        ),
        ("Org", org.value, _source_label(org.source, ORG_ENV_VAR)),
        ("Node org", node_org_value, _source_label(node_org_source, ORG_ENV_VAR)),
    ]
    # Size the value column to its contents rather than a fixed width: a long
    # API URL would otherwise shove the source column out of alignment.
    value_width = max(len(value) for _, value, _ in rows)
    for label, value, source in rows:
        # soft_wrap: values are URLs and filesystem paths, which Rich would
        # otherwise hard-break mid-token to fit the console (splitting
        # `config.json` across lines on a narrow terminal). Let the terminal
        # wrap instead, so the value stays greppable and copy-pasteable.
        console.print(
            f"  [bold]{label:<8}[/bold] {escape(f'{value:<{value_width}}')}  "
            f"[dim]({escape(source)})[/dim]",
            soft_wrap=True,
        )

    # Every variable is listed whether or not it is set, so the names are
    # discoverable from the command people already run to ask "what am I
    # pointed at". Bare names, no `$`, so one pastes straight after `export`.
    # Values stay out: the rows above have them, with the token masked.
    env_vars = [
        (auth.API_URL_ENV_VAR, resolved.api_url_source),
        (auth.TOKEN_ENV_VAR, resolved.token_source),
        (ORG_ENV_VAR, org.source),
    ]
    name_width = max(len(name) for name, _ in env_vars)
    console.print("\n  [bold]Environment overrides[/bold]")
    for name, source in env_vars:
        console.print(f"    {name:<{name_width}}  {_env_state(name, source)}")

    if resolved.token is None:
        console.print(
            f"\n[red]Not authenticated.[/red] Run `yertle login` or set ${auth.TOKEN_ENV_VAR}.",
        )
        # Still exit 1: this is a precondition check for commands that need a
        # token. The hint is for the person reading it, who may not.
        console.print(
            "[dim]Public organizations can be read without one: yertle nodes tree --org <id>[/dim]",
        )
        raise typer.Exit(code=1)
