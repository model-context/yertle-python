"""Architectural invariants, enforced as tests.

These assert properties of the *source tree* rather than of any single
function: that credential handling stays in one module, that subprocess
execution stays behind one helper, and that the MCP surface stays read-only.

Each invariant is one an ordinary code review would have to catch by eye, and
so is exactly the kind that erodes one reasonable-looking change at a time.
Encoding them here makes the erosion a failing test instead of a discovery
six months later.

If an invariant genuinely needs to change, change it here deliberately — the
docstring on each test says what the rule protects.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src" / "yertle"

AUTH_MODULE = SRC / "shared" / "auth.py"
CLIENT_MODULE = SRC / "_client.py"
PUBLIC_MODULE = SRC / "public.py"
SHELL_MODULE = SRC / "sre" / "tools" / "_shell.py"
CLI_PACKAGE = SRC / "cli"

CREDENTIAL_ENV_VARS = ("YERTLE_TOKEN", "YERTLE_API_URL")


def _python_files() -> list[Path]:
    return sorted(p for p in SRC.rglob("*.py") if "__pycache__" not in p.parts)


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(), filename=str(path))


@pytest.fixture(scope="module")
def source_files() -> list[Path]:
    files = _python_files()
    # Guard against the walk silently matching nothing (a moved package root
    # would otherwise make every test below vacuously pass).
    assert len(files) > 5, f"expected to find the package source under {SRC}"
    return files


def _rel(path: Path) -> str:
    return str(path.relative_to(SRC.parent.parent))


def test_credentials_are_resolved_only_in_shared_auth(source_files: list[Path]) -> None:
    """`shared/auth.py` is the single source of truth for credential resolution.

    The SDK, CLI, and MCP server each need a token and an API URL, and each is
    a plausible place to "just read the env var". Doing so forks the precedence
    chain documented in `auth.resolve()` — the failure mode is a surface that
    honors `$YERTLE_TOKEN` but silently ignores `~/.yertle/config.json`.

    That includes deciding a token is *absent*. Since anonymous reads, a
    missing token is a state `resolve()` reports rather than an error, and a
    surface checking `$YERTLE_TOKEN` itself would read a config-file login as
    anonymous and send a member to the public routes.
    """
    offenders: list[str] = []
    for path in source_files:
        if path == AUTH_MODULE:
            continue
        for node in ast.walk(_parse(path)):
            if isinstance(node, ast.Constant) and node.value in CREDENTIAL_ENV_VARS:
                offenders.append(f"{_rel(path)}:{node.lineno} references {node.value!r}")

    assert not offenders, (
        "Credential environment variables must only be read in shared/auth.py. "
        "Use `auth.resolve()` / `auth.resolve_credentials()` instead:\n  " + "\n  ".join(offenders)
    )


def test_config_path_is_not_reconstructed(source_files: list[Path]) -> None:
    """Only `shared/auth.py` knows where the config file lives.

    Same reasoning as the env vars: a second module joining `.yertle` and
    `config.json` itself is a second definition of the config location that
    will not move when the first one does.
    """
    offenders = [
        f"{_rel(path)}:{node.lineno}"
        for path in source_files
        if path != AUTH_MODULE
        for node in ast.walk(_parse(path))
        if isinstance(node, ast.Constant) and node.value in (".yertle", "config.json")
    ]
    assert not offenders, (
        "Import `auth.CONFIG_PATH` rather than rebuilding the config path:\n  "
        + "\n  ".join(offenders)
    )


def test_cli_calls_the_sdk_not_the_wire_layer(source_files: list[Path]) -> None:
    """CLI commands go through `yertle.<resource>`, never `yertle_client.api`.

    Both layers can reach the same endpoint, so the tempting shortcut in a new
    command is to import the generated function directly. Taking it gives the
    endpoint two implementations — one the CLI uses, one library users get —
    which then drift in their error handling and response unwrapping. Routing
    the CLI through the SDK also means every command ships an SDK function,
    rather than the two surfaces being built twice.

    Wire *types* stay allowed: rendering and error handling legitimately name
    `yertle_client.errors` and `yertle_client.models`.
    """
    offenders: list[str] = []
    for path in source_files:
        if CLI_PACKAGE not in path.parents:
            continue
        for node in ast.walk(_parse(path)):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                "yertle_client.api",
            ):
                offenders.append(f"{_rel(path)}:{node.lineno} imports {node.module}")
            elif isinstance(node, ast.Import):
                offenders.extend(
                    f"{_rel(path)}:{node.lineno} imports {alias.name}"
                    for alias in node.names
                    if alias.name.startswith("yertle_client.api")
                )

    assert not offenders, (
        "CLI commands must call the SDK (`yertle.orgs`, `yertle.nodes`, …) rather "
        "than the generated wire layer:\n  " + "\n  ".join(offenders)
    )


def _names_used(tree: ast.Module) -> set[str]:
    """Every name a module imports or refers to, including `module.attribute` access.

    Imports are matched on the original name, not the alias, so `import x as y`
    cannot hide a use of `x`.
    """
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.Name):
            names.add(node.id)
    return names


def test_anonymous_reads_only_reach_public_routes(source_files: list[Path]) -> None:
    """The token-less client is used by `yertle/public.py` alone, for `/public` routes alone.

    Since anonymous reads exist, "no token" is no longer an error by itself —
    `auth.resolve()` reports it and the caller decides. The risk that opens is
    a command quietly falling back to the anonymous client for a route that
    needs a token: at best a confusing 401, at worst a write path that looks
    like it should work. So the anonymous client is confined to one module,
    and that module may only call the generated `public` bindings, which are
    the backend's unauthenticated read router and nothing else.
    """
    users = [
        _rel(path)
        for path in source_files
        if path not in (AUTH_MODULE, CLIENT_MODULE)
        and {"anonymous_client", "get_anonymous_client"} & _names_used(_parse(path))
    ]
    assert users == [_rel(PUBLIC_MODULE)], (
        "Only yertle/public.py may use the anonymous client; everything else "
        f"needs a token and goes through `client()`. Found: {users}"
    )

    imported_modules = {
        node.module or ""
        for node in ast.walk(_parse(PUBLIC_MODULE))
        if isinstance(node, ast.ImportFrom)
    }
    wire_modules = {module for module in imported_modules if module.startswith("yertle_client.api")}
    assert wire_modules == {"yertle_client.api.public"}, (
        "yertle/public.py sends no token, so it may only call the backend's "
        f"public routes (`yertle_client.api.public`). It imports: {sorted(wire_modules)}"
    )


def test_subprocess_is_only_used_by_the_shell_helper(source_files: list[Path]) -> None:
    """Every shell-out goes through `sre/tools/_shell.py::run_cli`.

    `run_cli` is where argv-only invocation, the timeout, and output truncation
    live. A tool that calls `subprocess` directly silently opts out of all
    three — the model can then be handed unbounded output, or the agent can
    hang on a command that never returns.
    """
    offenders: list[str] = []
    for path in source_files:
        if path == SHELL_MODULE:
            continue
        for node in ast.walk(_parse(path)):
            if isinstance(node, ast.Import):
                offenders += [
                    f"{_rel(path)}:{node.lineno} imports {alias.name}"
                    for alias in node.names
                    if alias.name == "subprocess"
                ]
            elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
                offenders.append(f"{_rel(path)}:{node.lineno} imports from subprocess")

    assert not offenders, (
        "Use `yertle.sre.tools._shell.run_cli` instead of calling subprocess "
        "directly:\n  " + "\n  ".join(offenders)
    )


def test_no_shell_true_anywhere(source_files: list[Path]) -> None:
    """`shell=True` is never acceptable in this package.

    Every command this package runs is assembled from model-supplied or
    user-supplied fragments. `shell=True` turns any of them into an injection
    point, which is why `run_cli` takes an argv list and documents that argv[0]
    is never passed through a shell.
    """
    offenders = [
        f"{_rel(path)}:{node.lineno}"
        for path in source_files
        for node in ast.walk(_parse(path))
        if isinstance(node, ast.keyword)
        and node.arg == "shell"
        and isinstance(node.value, ast.Constant)
        and node.value.value is True
    ]
    assert not offenders, "`shell=True` is banned:\n  " + "\n  ".join(offenders)


def test_mcp_route_maps_stay_read_only() -> None:
    """The MCP server mounts GET operations and excludes everything else.

    `mcp/server.py` builds its tool surface from the backend's live OpenAPI
    spec, so the set of mounted operations changes whenever the backend does.
    Read-only-ness is therefore a property of the RouteMap filter, not of any
    reviewed list of tools: the trailing catch-all EXCLUDE is the only thing
    standing between a newly added mutating endpoint and an agent calling it.
    """
    source = (SRC / "mcp" / "server.py").read_text()

    assert 'RouteMap(methods=["GET"], mcp_type=MCPType.TOOL)' in source, (
        "The GET-only RouteMap in mcp/server.py has changed shape. If the MCP "
        "surface is meant to expose non-GET operations, that is a product "
        "decision — make it explicitly."
    )
    assert 'RouteMap(pattern=r".*", mcp_type=MCPType.EXCLUDE)' in source, (
        "The catch-all EXCLUDE RouteMap is missing from mcp/server.py. Without "
        "it, endpoints the backend adds later are mounted by default."
    )
    assert source.index('methods=["GET"]') < source.index("MCPType.EXCLUDE"), (
        "The catch-all EXCLUDE must come last — route maps are matched in "
        "order, so an EXCLUDE placed first swallows the GET mount."
    )


def test_clients_are_built_only_in_shared_auth(source_files: list[Path]) -> None:
    """Every client is built by `build_client` or `build_anonymous_client`.

    Those attach the hook that raises `UnexpectedStatus` for any 4xx or 5xx. A
    client constructed anywhere else lacks it, and answers a status the
    backend's spec declares (401, 403, 404, 409 since yertle-client 0.7.0)
    with a parsed error body instead of an exception: the CLI then reports
    "Unexpected response" where it used to explain the failure.
    """
    offenders: list[str] = []
    for path in source_files:
        if path == AUTH_MODULE:
            continue
        for node in ast.walk(_parse(path)):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in ("AuthenticatedClient", "Client")
            ):
                offenders.append(f"{_rel(path)}:{node.lineno} constructs {node.func.id}")

    assert not offenders, "Build clients with shared/auth.py:\n" + "\n".join(offenders)
