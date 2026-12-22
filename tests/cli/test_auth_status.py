"""Tests for the `yertle auth status` command."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests._output import plain
from yertle.cli.commands.auth import _mask_token
from yertle.cli.commands.login import _web_url_for
from yertle.cli.main import app
from yertle.shared import auth as auth_mod

runner = CliRunner()


@pytest.fixture
def isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cfg_path = tmp_path / ".yertle" / "config.json"
    monkeypatch.setattr(auth_mod, "CONFIG_PATH", cfg_path)
    monkeypatch.delenv("YERTLE_TOKEN", raising=False)
    monkeypatch.delenv("YERTLE_API_URL", raising=False)
    monkeypatch.delenv("YERTLE_ORG", raising=False)
    return cfg_path


def test_status_shows_env_provenance(
    isolated_config: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("YERTLE_TOKEN", "yrt_abcdefghijklmnopqrstuvwxyz")
    monkeypatch.setenv("YERTLE_API_URL", "http://localhost:8000")

    result = runner.invoke(app, ["auth", "status"])

    assert result.exit_code == 0
    assert "http://localhost:8000" in result.output
    assert "$YERTLE_API_URL" in result.output
    assert "$YERTLE_TOKEN" in result.output


def test_status_never_prints_the_raw_token(
    isolated_config: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "yrt_abcdefghijklmnopqrstuvwxyz"
    monkeypatch.setenv("YERTLE_TOKEN", secret)

    result = runner.invoke(app, ["auth", "status"])

    assert secret not in result.output
    assert "yrt_abcd" in result.output  # enough to identify which token


def test_status_shows_config_provenance(
    isolated_config: Path,
) -> None:
    isolated_config.parent.mkdir(parents=True)
    isolated_config.write_text(
        json.dumps({"token": "cfg-token-long-enough", "api_url": "https://cfg.example"})
    )

    result = runner.invoke(app, ["auth", "status"])

    assert result.exit_code == 0
    assert "https://cfg.example" in result.output
    assert "config.json" in result.output


def test_status_exits_nonzero_when_unauthenticated(isolated_config: Path) -> None:
    result = runner.invoke(app, ["auth", "status"])

    assert result.exit_code == 1
    assert "Not authenticated" in result.output


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("yrt_abcdefghijklmnopqrstuvwxyz", "yrt_abcd…wxyz"),
        ("short", "*****"),
        ("exactly-16-chars", "*" * 16),
    ],
)
def test_mask_token(token: str, expected: str) -> None:
    assert _mask_token(token) == expected


def test_status_does_not_wrap_long_paths_on_a_narrow_console(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: Rich hard-broke the config path mid-token to fit the console.

    Values are URLs and filesystem paths — breaking them across lines makes the
    output neither greppable nor copy-pasteable. Asserts the path appears
    *contiguously*: checking for a substring like `config.json` instead would
    only catch the bug when a line break happened to land inside that literal.
    """
    cfg_path = tmp_path / "a-fairly-long-directory-name-like-ci-produces" / "config.json"
    monkeypatch.setattr(auth_mod, "CONFIG_PATH", cfg_path)
    monkeypatch.delenv("YERTLE_TOKEN", raising=False)
    monkeypatch.delenv("YERTLE_API_URL", raising=False)
    monkeypatch.setenv("COLUMNS", "40")
    cfg_path.parent.mkdir(parents=True)
    cfg_path.write_text(
        json.dumps({"token": "cfg-token-long-enough", "api_url": "https://cfg.example"})
    )

    result = runner.invoke(app, ["auth", "status"])

    assert result.exit_code == 0
    assert str(cfg_path) in result.output
    assert "https://cfg.example" in result.output


@pytest.mark.parametrize(
    ("api_url", "expected"),
    [
        ("https://api.yertle.com", "https://yertle.com"),
        ("https://api.dev.yertle.com", "https://dev.yertle.com"),
        ("http://localhost:8000", "http://localhost:3000"),
        ("http://127.0.0.1:8000", "http://127.0.0.1:3000"),
        ("https://yertle.internal", None),  # can't derive — don't guess
        ("not-a-url", None),
    ],
)
def test_web_url_for(api_url: str, expected: str | None) -> None:
    """PATs are minted in the web app, so login must not point at the API host."""
    assert _web_url_for(api_url) == expected


def test_login_rejects_an_empty_token(
    isolated_config: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An empty token would persist a config that resolves as unauthenticated."""
    monkeypatch.setattr("yertle.cli.commands.login.typer.prompt", lambda *a, **k: "   ")

    result = runner.invoke(app, ["login", "--api-url", "http://localhost:8000"])

    assert result.exit_code == 1
    assert not isolated_config.exists()


# --- `yertle login` defaults -------------------------------------------------


def test_login_defaults_to_production(
    isolated_config: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bare `yertle login` should work. Requiring --api-url taxed the common case."""
    monkeypatch.setattr("yertle.cli.commands.login.typer.prompt", lambda *a, **k: "yrt_abc")

    result = runner.invoke(app, ["login"])

    assert result.exit_code == 0, result.output
    assert json.loads(isolated_config.read_text())["api_url"] == auth_mod.DEFAULT_API_URL


def test_login_still_accepts_an_explicit_backend(
    isolated_config: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The flag is for persisting a non-prod choice; $YERTLE_API_URL is for one-offs."""
    monkeypatch.setattr("yertle.cli.commands.login.typer.prompt", lambda *a, **k: "yrt_abc")

    result = runner.invoke(app, ["login", "--api-url", "https://api.dev.yertle.com"])

    assert result.exit_code == 0, result.output
    assert json.loads(isolated_config.read_text())["api_url"] == "https://api.dev.yertle.com"


def test_login_names_the_backend_it_saved(
    isolated_config: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With a default in play, "saved" alone does not say which backend."""
    monkeypatch.setattr("yertle.cli.commands.login.typer.prompt", lambda *a, **k: "yrt_abc")

    result = runner.invoke(app, ["login", "--api-url", "https://api.dev.yertle.com"])

    assert "https://api.dev.yertle.com" in result.output


def test_login_points_at_the_tokens_page(
    isolated_config: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The web app serves token management at /tokens; it was /settings."""
    monkeypatch.setattr("yertle.cli.commands.login.typer.prompt", lambda *a, **k: "yrt_abc")

    result = runner.invoke(app, ["login", "--api-url", "https://api.dev.yertle.com"])

    assert "https://dev.yertle.com/tokens" in plain(result.output)


def test_login_binds_the_token_to_its_backend(
    isolated_config: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both keys are written together.

    A token is only valid against the backend that issued it. Saving the token
    without the URL would let a dev token resolve against production later and
    fail as an opaque 401 — the exact confusion `auth status` exists to
    diagnose.
    """
    monkeypatch.setattr("yertle.cli.commands.login.typer.prompt", lambda *a, **k: "yrt_dev")

    runner.invoke(app, ["login", "--api-url", "https://api.dev.yertle.com"])

    stored = json.loads(isolated_config.read_text())
    assert stored == {"api_url": "https://api.dev.yertle.com", "token": "yrt_dev"}


def test_login_stays_vague_when_the_web_url_is_not_derivable(
    isolated_config: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Better vague than confidently wrong.

    PATs are minted in the web app, not the API, so a self-hosted backend whose
    host follows no known convention gets a generic prompt rather than a
    guessed URL that 404s on a user's first interaction.
    """
    monkeypatch.setattr("yertle.cli.commands.login.typer.prompt", lambda *a, **k: "yrt_abc")

    result = runner.invoke(app, ["login", "--api-url", "https://yertle.internal.example"])

    assert result.exit_code == 0, result.output
    assert "Tokens page of your" in result.output
    assert "/tokens" not in result.output


_DEFAULT_ORG = "8f14e45f-ceea-467a-9575-28db8d0dc4db"


def test_status_says_node_commands_look_the_org_up(isolated_config: Path) -> None:
    """And an org saved by the old `orgs use` is not reported as in effect."""
    isolated_config.parent.mkdir(parents=True)
    isolated_config.write_text(json.dumps({"token": "cfg-token-long-enough", "org": _DEFAULT_ORG}))

    out = plain(runner.invoke(app, ["auth", "status"]).output)

    assert "Org all (default)" in out
    assert "Node org — (looked up from node)" in out


def test_status_shows_a_named_org_for_node_commands(
    isolated_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("YERTLE_ORG", "not-validated-here")

    out = plain(runner.invoke(app, ["auth", "status"]).output)

    assert "Node org not-validated-here (from $YERTLE_ORG)" in out


# --- environment overrides ---------------------------------------------------


def test_status_lists_every_override_variable_when_none_is_set(isolated_config: Path) -> None:
    """The names have to be discoverable before anyone has set one."""
    out = plain(runner.invoke(app, ["auth", "status"]).output)

    assert "Environment overrides" in out
    assert "YERTLE_API_URL not set" in out
    assert "YERTLE_TOKEN not set" in out
    assert "YERTLE_ORG not set" in out


def test_status_marks_the_override_variables_that_are_set(
    isolated_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("YERTLE_API_URL", "http://localhost:8000")
    monkeypatch.setenv("YERTLE_ORG", "abc12345")

    out = plain(runner.invoke(app, ["auth", "status"]).output)

    assert "YERTLE_API_URL set" in out
    assert "YERTLE_ORG set" in out
    assert "YERTLE_TOKEN not set" in out


def test_status_flags_an_empty_override_variable_as_ignored(
    isolated_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`YERTLE_TOKEN=` in a sourced env file: present, and silently skipped."""
    monkeypatch.setenv("YERTLE_TOKEN", "")
    monkeypatch.setenv("YERTLE_ORG", "  ")

    out = plain(runner.invoke(app, ["auth", "status"]).output)

    assert "YERTLE_TOKEN set but empty (ignored)" in out
    assert "YERTLE_ORG set but empty (ignored)" in out


def test_status_names_the_config_value_an_env_var_overrides(
    isolated_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    isolated_config.parent.mkdir(parents=True)
    isolated_config.write_text(
        json.dumps({"token": "yrt_config0000000000000000cfgx", "api_url": "https://cfg.example"})
    )
    monkeypatch.setenv("YERTLE_API_URL", "http://localhost:8000")
    monkeypatch.setenv("YERTLE_TOKEN", "yrt_envenvenvenvenvenvenvenvenvx")

    out = plain(runner.invoke(app, ["auth", "status"]).output)

    assert "(from $YERTLE_API_URL, overrides config: https://cfg.example)" in out
    assert "(from $YERTLE_TOKEN, overrides config: yrt_conf…cfgx)" in out
    assert "yrt_config0000000000000000cfgx" not in out


def test_status_does_not_report_an_override_of_an_identical_value(
    isolated_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    isolated_config.parent.mkdir(parents=True)
    isolated_config.write_text(json.dumps({"api_url": "https://cfg.example"}))
    monkeypatch.setenv("YERTLE_API_URL", "https://cfg.example")

    out = plain(runner.invoke(app, ["auth", "status"]).output)

    assert "(from $YERTLE_API_URL)" in out
    assert "overrides config" not in out
