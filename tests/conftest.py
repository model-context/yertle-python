"""Shared fixtures.

Both fixtures here exist to stop one test's ambient state leaking into the
next — or, worse, the developer's own machine leaking into the suite.
"""

import io
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests._public_api import PublicAPI
from tests._public_api import install as install_public_api
from yertle import _client as _client_module
from yertle.shared import auth


@pytest.fixture(autouse=True)
def reset_default_client() -> Iterator[None]:
    """Ensure each test starts and ends with a fresh lazy-init cache.

    The SDK caches its default client in a module-level singleton
    (`yertle._client._default_client`), so without a reset one test's client
    leaks into the next and a mocked-credentials test can silently pass on a
    client another test built.
    """
    _client_module._default_client = None  # pyright: ignore[reportPrivateUsage]
    _client_module._anonymous_client = None  # pyright: ignore[reportPrivateUsage]
    yield
    _client_module._default_client = None  # pyright: ignore[reportPrivateUsage]
    _client_module._anonymous_client = None  # pyright: ignore[reportPrivateUsage]


@pytest.fixture(autouse=True)
def isolate_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Point config and credential env vars somewhere the test owns.

    Without this the suite reads `~/.yertle/config.json`, so results depend on
    whether the developer happens to have run `yertle login` (or, before it
    was removed, `yertle orgs use`). That is not hypothetical: after `orgs
    use` landed, three tree tests began failing locally and passing in CI,
    purely because CI has no config file and a laptop does.

    Tests that need a specific value still set it — `monkeypatch` applies in
    order, so a later `setenv`/`setattr` in a test overrides this.
    """
    monkeypatch.setattr(auth, "CONFIG_PATH", tmp_path / "isolated-config.json")
    for var in (auth.TOKEN_ENV_VAR, auth.API_URL_ENV_VAR, "YERTLE_ORG"):
        monkeypatch.delenv(var, raising=False)
    # Guard against a future env var being added to auth.py without being
    # cleared here — a leaked credential var is how this class of flake starts.
    assert not [k for k in os.environ if k.startswith("YERTLE_")], (
        "a YERTLE_* env var leaked into the test environment"
    )


@pytest.fixture
def token(monkeypatch: pytest.MonkeyPatch) -> str:
    """Resolve a (fake) token, so commands take their authenticated path.

    Without a token, read commands switch to the public routes. A test that
    mocks the authenticated SDK call and forgets this would otherwise pass or
    fail on the anonymous path instead — use it on any module that exercises
    a member's view.
    """
    value = "yrt_test_token_for_the_suite"
    monkeypatch.setenv(auth.TOKEN_ENV_VAR, value)
    return value


@pytest.fixture
def public_api() -> PublicAPI:
    """Serve captured `/public` responses to `yertle.public`. See `tests/_public_api.py`."""
    return install_public_api()


class _Terminal(io.StringIO):
    """A text buffer that answers `isatty()` the way a terminal does."""

    def isatty(self) -> bool:
        return True


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> io.StringIO:
    """An 80-column colour terminal to print to: `with redirect_stdout(terminal):`.

    Rich and Click both decide how to print by asking the stream and the
    environment, so this changes what they are asked rather than patching the
    code that asks: a real `Console` does the rendering. `CliRunner` cannot
    stand in here — its stdout is never a terminal — so a test using this
    calls the app directly.

    The test redirects stdout itself because pytest reinstalls its own capture
    stream after fixtures are set up, undoing a redirect made here.
    """
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("COLUMNS", "80")
    for var in ("NO_COLOR", "FORCE_COLOR", "TTY_COMPATIBLE"):
        monkeypatch.delenv(var, raising=False)
    return _Terminal()
