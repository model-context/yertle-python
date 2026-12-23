"""Credential resolution and client construction.

Single source of truth for:

- The token + API URL precedence chain (`$YERTLE_TOKEN` env > `~/.yertle/config.json`
  > none; URL falls back to `$YERTLE_API_URL` > config > prod default).
- Constructing a `yertle_client.AuthenticatedClient` configured the way the CLI,
  MCP server, and SDK all expect, and the anonymous `Client` that reads public
  organizations without a token.

Consumers:
- `yertle.cli.main` — uses `get_client`, `save_credentials`, `AuthError`,
  `CONFIG_PATH` during `yertle login` and `yertle orgs`, and `resolve` for
  `yertle auth status`.
- `yertle.mcp.server` — uses `resolve_credentials` (pure tuple-of-strings, no
  `AuthenticatedClient` needed since FastMCP wires its own `httpx.AsyncClient`).
- `yertle._client` — uses `get_client`, `get_anonymous_client` and
  `DEFAULT_API_URL` for the SDK's lazy default clients and `configure()`.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from yertle_client.client import AuthenticatedClient, Client
from yertle_client.errors import UnexpectedStatus

if TYPE_CHECKING:
    import httpx

CONFIG_PATH = Path.home() / ".yertle" / "config.json"
DEFAULT_API_URL = "https://api.yertle.com"

TOKEN_ENV_VAR = "YERTLE_TOKEN"
API_URL_ENV_VAR = "YERTLE_API_URL"

#: What every surface says when a command needs a token and none resolved.
NOT_AUTHENTICATED = f"Not authenticated. Run `yertle login` or set ${TOKEN_ENV_VAR}."

# The config holds a bearer token, so it is owner-only — matching `gh`'s
# hosts.yml and `~/.aws/credentials`. Set explicitly rather than inherited
# from the caller's umask: under the common default of 022 the token would
# otherwise land world-readable.
_CONFIG_MODE = 0o600
_CONFIG_DIR_MODE = 0o700


class AuthError(Exception):
    """Raised when no credentials can be resolved.

    The CLI catches this in `cli/main.py` and the MCP server's `main()` catches
    it to render a clean message (not a traceback). The string `str(error)` IS
    the user-facing message.
    """


class Source(StrEnum):
    """Where a resolved credential value came from.

    Reported by `yertle auth status` so a user can see which of the two
    possible sources actually won for each key. Rendering (the `$YERTLE_TOKEN`
    / `~/.yertle/config.json` labels) belongs to the CLI, not here.

    The CLI reuses it for the organization, which has one source no
    credential does: `LOOKUP`, an org asked of the backend for a node id.
    """

    FLAG = "flag"
    ENV = "env"
    CONFIG = "config"
    DEFAULT = "default"
    MISSING = "missing"
    LOOKUP = "lookup"


@dataclass(frozen=True)
class ResolvedCredentials:
    """Effective credentials plus the provenance of each key.

    `token` is `None` when no token could be resolved — `resolve()` reports
    that state rather than raising so `yertle auth status` can render it.
    Callers that need a usable token go through `resolve_credentials()`.
    """

    token: str | None
    api_url: str
    token_source: Source
    api_url_source: Source
    # The config-file value an environment variable is overriding, when the
    # two differ. An env var that wins is otherwise indistinguishable from one
    # that is the only source, and the mismatch is the interesting case: a
    # token saved for one backend, a URL exported for another.
    shadowed_token: str | None = None
    shadowed_api_url: str | None = None


def _read_config() -> dict[str, str]:
    """Return the parsed config file, or `{}` if it does not exist.

    A corrupt file raises `AuthError` rather than a bare `JSONDecodeError`, so
    every failure in this module reaches the user as a sentence instead of a
    traceback — and names the file they need to fix.
    """
    if not CONFIG_PATH.exists():
        return {}
    try:
        return json.loads(CONFIG_PATH.read_text())
    except json.JSONDecodeError as e:
        raise AuthError(
            f"Config at {CONFIG_PATH} is not valid JSON ({e}). "
            f"Fix or delete it, then run `yertle login`.",
        ) from e


def _write_config(updates: dict[str, str], *, drop: tuple[str, ...] = ()) -> None:
    """Merge `updates` into ~/.yertle/config.json, removing the keys in `drop`.

    Merges rather than replaces, so keys this version does not know about
    survive — and so writing one setting cannot drop another.

    Writes via a temp file in the same directory plus `os.replace`, which is
    atomic: an interrupted or failed write cannot truncate a working config,
    and the token is never briefly visible at a wider mode. `mkstemp` creates
    the file 0600 regardless of umask, and `os.replace` preserves that.
    """
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    # `exist_ok=True` won't tighten a directory an earlier version created
    # under a loose umask, so set the mode unconditionally.
    CONFIG_PATH.parent.chmod(_CONFIG_DIR_MODE)

    config = _read_config()
    config.update(updates)
    for key in drop:
        config.pop(key, None)

    fd, tmp_name = tempfile.mkstemp(dir=CONFIG_PATH.parent, prefix=".config-", suffix=".json")
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, _CONFIG_MODE)  # explicit: mkstemp's 0600 is not contractual
        with os.fdopen(fd, "w") as handle:
            json.dump(config, handle, indent=2)
            handle.write("\n")
        os.replace(tmp_path, CONFIG_PATH)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def save_credentials(api_url: str, token: str) -> None:
    """Persist `api_url` and `token` to ~/.yertle/config.json."""
    _write_config({"api_url": api_url, "token": token})


def forget_saved_org() -> str | None:
    """Remove a default org saved by `yertle orgs use`, returning it if there was one.

    `orgs use` is gone, and the org it saved is no longer read: a default
    nobody can see was narrowing `nodes list` and `nodes tree` without
    saying so. Config files written before still carry the key, so the CLI
    removes it the first time it looks, and the caller says so once.

    Lives here because this module owns `~/.yertle/config.json` (invariant 1).
    """
    org = _read_config().get("org")
    if org is None:
        return None
    _write_config({}, drop=("org",))
    return str(org) or None


def resolve() -> ResolvedCredentials:
    """Resolve credentials with provenance, without raising on a missing token.

    Precedence is applied **per key**, matching `gh` / `aws-cli` — the two
    settings can come from different sources:

    - **Token**: `$YERTLE_TOKEN` env > config file > `None` (`Source.MISSING`)
    - **API URL**: `$YERTLE_API_URL` env > config file > `DEFAULT_API_URL`

    A missing token is not an error: it means **anonymous**. The URL resolves
    either way, so a caller with no token can still read public organizations
    through `get_anonymous_client()`. Whether anonymous is good enough is the
    caller's decision, not this function's — anything that needs a token goes
    through `resolve_credentials()`, which raises `AuthError`. Until anonymous
    reads existed, "no token" meant "cannot proceed" everywhere, and this
    docstring said so by omission.

    Because the keys resolve independently, a config-file token can pair with
    an env-var URL. That combination is legitimate (and the reason `yertle auth
    status` exists) but is also how a token issued by one backend ends up
    pointed at another, which surfaces as an opaque 401.
    """
    cfg = _read_config()

    shadowed_token = shadowed_api_url = None

    if token := os.environ.get(TOKEN_ENV_VAR):
        token_source = Source.ENV
        shadowed_token = _shadowed(cfg.get("token"), by=token)
    elif token := cfg.get("token"):
        token_source = Source.CONFIG
    else:
        token, token_source = None, Source.MISSING

    if api_url := os.environ.get(API_URL_ENV_VAR):
        api_url_source = Source.ENV
        shadowed_api_url = _shadowed(cfg.get("api_url"), by=api_url)
    elif api_url := cfg.get("api_url"):
        api_url_source = Source.CONFIG
    else:
        api_url, api_url_source = DEFAULT_API_URL, Source.DEFAULT

    return ResolvedCredentials(
        token=token,
        api_url=api_url,
        token_source=token_source,
        api_url_source=api_url_source,
        shadowed_token=shadowed_token,
        shadowed_api_url=shadowed_api_url,
    )


def _shadowed(configured: str | None, *, by: str) -> str | None:
    """The config value an env var displaced, or `None` if nothing was lost.

    An env var that repeats the config value overrides nothing worth
    reporting.
    """
    return configured if configured and configured != by else None


def env_var_present(name: str) -> bool:
    """Whether `name` exists in the environment at all, even if empty.

    For `yertle auth status`, which lists the override variables so they are
    discoverable. Presence is deliberately a different question from the one
    `resolve()` asks: an empty `YERTLE_TOKEN=` from a sourced env file is
    present yet ignored, and status says so. It lives here so the credential
    variables are still only ever read in this module.
    """
    return name in os.environ


def resolve_credentials() -> tuple[str, str]:
    """Return `(token, api_url)`, raising `AuthError` if no token is available.

    Thin wrapper over `resolve()` so the precedence logic lives in exactly one
    place. `YERTLE_TOKEN=yrt_...` alone is sufficient in production — the URL
    defaults to `https://api.yertle.com`. Local dev still needs to point at
    `localhost:8000` via env var or `yertle login --api-url`.
    """
    resolved = resolve()
    if resolved.token is None:
        raise AuthError(NOT_AUTHENTICATED)
    return resolved.token, resolved.api_url


_ERROR_STATUS = 400


def _raise_for_error_status(response: httpx.Response) -> None:
    """Raise `UnexpectedStatus` for any 4xx or 5xx, whatever the spec declares.

    The generated client's own `raise_on_unexpected_status` raises only for a
    status the backend's OpenAPI spec does not declare, and for one it does
    declare returns the parsed error body where a result was expected. So
    which answers were exceptions depended on the spec: when the backend began
    declaring 401, 403, 404 and 409 (yertle#669, yertle-client 0.7.0), every
    one of them stopped raising, and the CLI's explanations of them with it.

    Raising here, before the generated code sees the response, makes the rule
    the SDK's own: a failed request is an exception, carrying the status and
    the body. That includes 422, which was always declared and used to arrive
    as a `RuntimeError` quoting a validation model's repr.
    """
    if response.status_code >= _ERROR_STATUS:
        response.read()
        raise UnexpectedStatus(response.status_code, response.content)


def _httpx_args(transport: httpx.BaseTransport | None) -> dict[str, Any]:
    args: dict[str, Any] = {"event_hooks": {"response": [_raise_for_error_status]}}
    if transport is not None:
        args["transport"] = transport
    return args


def build_client(
    api_url: str, token: str, *, transport: httpx.BaseTransport | None = None
) -> AuthenticatedClient:
    """An `AuthenticatedClient` for `api_url`, configured as every surface expects.

    Every client the package makes is built here or in
    `build_anonymous_client`, so that they all fail the same way: see
    `_raise_for_error_status`. `transport` is for tests, which serve captured
    responses through an `httpx.MockTransport`.
    """
    return AuthenticatedClient(
        base_url=api_url,
        token=token,
        raise_on_unexpected_status=True,
        httpx_args=_httpx_args(transport),
    )


def build_anonymous_client(api_url: str, *, transport: httpx.BaseTransport | None = None) -> Client:
    """A `Client` that sends no token; otherwise as `build_client`."""
    return Client(
        base_url=api_url,
        raise_on_unexpected_status=True,
        httpx_args=_httpx_args(transport),
    )


def get_client() -> AuthenticatedClient:
    """Resolve credentials and return a configured `AuthenticatedClient`.

    A failed request raises `UnexpectedStatus` (see `_raise_for_error_status`);
    the CLI's error handler in `cli/_errors.py` catches it and renders a
    URL-aware message.
    """
    token, api_url = resolve_credentials()
    return build_client(api_url, token)


def get_anonymous_client() -> Client:
    """Return a `Client` that sends no token, pointed at the resolved API URL.

    For the `/public/...` routes, which serve organizations marked public to
    anyone. It deliberately ignores a resolved token rather than attaching it:
    those routes do not read one, and a request that carries no credential
    cannot leak one to a backend it was not issued by.

    Fails the same way as `get_client()`. The public routes answer 404 for an
    org that is private *or* does not exist, and the CLI needs that 404 as an
    exception to explain it.
    """
    return build_anonymous_client(resolve().api_url)
