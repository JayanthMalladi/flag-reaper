"""Hermetic tests for demo-app/pyapp/run.py — the py shop's live entrypoint.

Only the PURE provider-selection decision is tested (no network, no uvicorn,
no Flagsmith): NODE_ENV -> key selection, FLAGSMITH_HOST/URL host resolution,
and the fallback to the stub provider when no key is set. This is the piece
that the docker-compose demo-app-py container exercises at boot.
"""
import pytest

from pyapp import run


@pytest.fixture(autouse=True)
def _clear_flag_env(monkeypatch):
    for k in ("FLAGSMITH_HOST", "FLAGSMITH_URL", "NODE_ENV",
              "DEV_API_KEY", "PROD_API_KEY", "PORT"):
        monkeypatch.delenv(k, raising=False)


def test_stub_when_no_key():
    mode, host, key = run.select_provider_mode()
    assert mode == "stub"
    assert key is None


def test_flagsmith_dev_env_uses_dev_key():
    import os
    os.environ["FLAGSMITH_HOST"] = "http://flagsmith:8080"
    os.environ["NODE_ENV"] = "dev"
    os.environ["DEV_API_KEY"] = "dev-key-123"
    os.environ["PROD_API_KEY"] = "prod-key-456"
    mode, host, key = run.select_provider_mode()
    assert mode == "flagsmith"
    assert host == "http://flagsmith:8080"
    assert key == "dev-key-123"


def test_flagsmith_prod_env_uses_prod_key():
    import os
    os.environ["NODE_ENV"] = "prod"
    os.environ["DEV_API_KEY"] = "dev-key-123"
    os.environ["PROD_API_KEY"] = "prod-key-456"
    mode, host, key = run.select_provider_mode()
    assert mode == "flagsmith"
    assert key == "prod-key-456"


def test_host_falls_back_to_url_then_default():
    import os
    os.environ["FLAGSMITH_URL"] = "http://localhost:8080"
    os.environ["DEV_API_KEY"] = "k"
    _, host, _ = run.select_provider_mode()
    assert host == "http://localhost:8080"
    del os.environ["FLAGSMITH_URL"]
    _, host, _ = run.select_provider_mode()
    assert host == "http://localhost:8080"  # the documented default


def test_trailing_slash_stripped_from_host():
    import os
    os.environ["FLAGSMITH_HOST"] = "http://flagsmith:8080/"
    os.environ["DEV_API_KEY"] = "k"
    _, host, _ = run.select_provider_mode()
    assert host == "http://flagsmith:8080"


def test_build_provider_installs_stub_and_reports_mode():
    # No key -> the stub provider is installed; no Flagsmith SDK is touched.
    _, mode = run.build_provider()
    assert mode == "stub"


def test_load_dotenv_sets_missing_keys_and_skips_existing(tmp_path, monkeypatch):
    import os
    # A .env that sets NEW_KEY and also re-sets ALREADY.
    envfile = tmp_path / ".env"
    envfile.write_text(
        "# comment\n"
        "NEW_KEY=fresh-value\n"
        "ALREADY=in-file\n"
        "\n"
        "SPACED =  spaced value  \n",
        encoding="utf-8")
    monkeypatch.delenv("NEW_KEY", raising=False)
    monkeypatch.delenv("ALREADY", raising=False)
    monkeypatch.delenv("SPACED", raising=False)
    monkeypatch.setenv("ALREADY", "in-env-wins")

    n = run.load_dotenv(str(envfile))

    # NEW_KEY + SPACED are new (ALREADY was pre-set) -> 2 newly set.
    assert n == 2
    assert os.environ["NEW_KEY"] == "fresh-value"
    assert os.environ["SPACED"] == "spaced value"
    # a pre-set key is NEVER overridden by the file
    assert os.environ["ALREADY"] == "in-env-wins"


def test_load_dotenv_missing_file_is_a_noop(tmp_path, monkeypatch):
    monkeypatch.delenv("NOPE_KEY", raising=False)
    assert run.load_dotenv(str(tmp_path / "does-not-exist.env")) == 0
