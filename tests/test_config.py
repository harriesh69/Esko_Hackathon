import pytest
from pydantic import ValidationError

from esko_brief.config import parse_bool, settings_from_env

FAKE_KEY = "sk-test-DO-NOT-LEAK-1234567890"


@pytest.fixture
def clean_env(monkeypatch):
    for name in (
        "LLM_PROVIDER",
        "LLM_MODEL_CLASSIFY",
        "LLM_MODEL_VISION",
        "LLM_MODEL_REASON",
        "LLM_BUDGET_USD",
        "OFFLINE",
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


@pytest.mark.parametrize(
    "raw,expected",
    [("1", True), ("true", True), ("YES", True), (" on ", True), ("0", False), ("", False), (None, False)],
)
def test_parse_bool(raw, expected):
    assert parse_bool(raw) is expected


def test_defaults(clean_env):
    s = settings_from_env(env_file=None)
    assert s.llm_provider == "anthropic"
    assert (s.model_for("classify"), s.model_for("vision")) == ("claude-sonnet-5-5", "claude-sonnet-5-5")
    assert s.model_for("reason") == "claude-opus-5-5"
    assert s.llm_budget_usd == 1.0
    assert s.offline is False
    assert s.has_api_key() is False


def test_offline_and_provider(clean_env):
    clean_env.setenv("OFFLINE", "1")
    clean_env.setenv("LLM_PROVIDER", "OpenAI")
    clean_env.setenv("OPENAI_API_KEY", FAKE_KEY)
    s = settings_from_env(env_file=None)
    assert s.offline is True
    assert s.llm_provider == "openai"
    assert s.has_api_key() is True


def test_invalid_provider_rejected(clean_env):
    clean_env.setenv("LLM_PROVIDER", "somethingelse")
    with pytest.raises(ValidationError):
        settings_from_env(env_file=None)


def test_key_never_in_repr(clean_env):
    clean_env.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    s = settings_from_env(env_file=None)
    assert FAKE_KEY not in repr(s)
    assert FAKE_KEY not in str(s)
    assert FAKE_KEY not in s.model_dump_json()


def test_gemini_provider_key_and_models(clean_env):
    clean_env.setenv("LLM_PROVIDER", "gemini")
    clean_env.setenv("GEMINI_API_KEY", FAKE_KEY)
    s = settings_from_env(env_file=None)
    assert s.has_api_key() and FAKE_KEY not in repr(s)
    assert s.model_for("classify") == s.model_for("vision") == "gemini-3.8-flash"
    assert s.model_for("reason") == "gemini-3.8-flash"
    clean_env.setenv("LLM_MODEL_VISION", "some-other-model")
    assert settings_from_env(env_file=None).model_for("vision") == "some-other-model"
