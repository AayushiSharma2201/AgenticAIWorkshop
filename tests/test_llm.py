"""Chapter 0 (course setup): reviewer.llm picks models from env and honours the test hook."""

import pytest

from reviewer import llm
from tests.fakes import FakeClient


@pytest.fixture(autouse=True)
def _clean_override():
    yield
    llm.reset_client()


def test_set_and_reset_client(monkeypatch):
    fake = FakeClient(["hi"])
    llm.set_client(fake)
    assert llm.get_client() is fake
    assert llm.get_client(max_retries=0) is fake

    llm.reset_client()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    assert llm.get_client() is not fake


def test_get_client_passes_max_retries(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    assert llm.get_client(max_retries=0).max_retries == 0


@pytest.mark.parametrize("role,var", sorted(llm.ROLE_ENV_VARS.items()))
def test_model_reads_role_variable(monkeypatch, role, var):
    monkeypatch.setenv(var, "model-from-env")
    assert llm.model(role) == "model-from-env"


@pytest.mark.parametrize("value", [None, "", "   "])
def test_model_missing_variable_names_it(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("PLANNER_MODEL", raising=False)
    else:
        monkeypatch.setenv("PLANNER_MODEL", value)
    with pytest.raises(RuntimeError, match="PLANNER_MODEL"):
        llm.model("planner")


def test_model_unknown_role():
    with pytest.raises(ValueError, match="review"):
        llm.model("summariser")


def test_require_api_key_exits_cleanly(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY"):
        llm.require_api_key()
