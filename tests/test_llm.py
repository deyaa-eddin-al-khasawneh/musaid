"""اختبارات اختيار المزوّد. لا تتصل بأي خادم.

كل اختبار يضبط متغيرات البيئة بنفسه (monkeypatch)، حتى لا يتأثر بملف .env عندك.
"""

import pytest

import llm


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for var in ("MODEL_PROVIDER", "MODEL_NAME", "GEMINI_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.setenv(var, "")     # فارغ، و load_dotenv لا يكتب فوق ما هو موجود


def test_default_provider_is_gemini(monkeypatch):
    monkeypatch.delenv("MODEL_PROVIDER")
    cfg = llm.provider_config()
    assert cfg["name"] == "gemini"
    assert "generativelanguage.googleapis.com" in cfg["base_url"]


def test_gemini_default_model_is_a_fixed_name(monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "gemini")
    model = llm.provider_config()["model"]
    assert model == "gemma-4-31b-it"
    assert "latest" not in model     # اسم ثابت، لا اسم يتغيّر تحتنا


def test_openai_has_a_pinned_model(monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "openai")
    assert llm.provider_config()["model"] == "gpt-4o-mini-2024-07-18"


def test_model_name_from_env_wins(monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "gemini")
    monkeypatch.setenv("MODEL_NAME", "some-model")
    assert llm.provider_config()["model"] == "some-model"


def test_retired_github_provider_is_gone(monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "github")
    with pytest.raises(SystemExit):
        llm.provider_config()


def test_missing_key_stops_with_clear_message(monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "gemini")
    with pytest.raises(SystemExit, match="GEMINI_API_KEY"):
        llm.make_client()


def test_missing_model_stops_and_points_to_list_models(monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-for-test")
    monkeypatch.setitem(llm.PROVIDERS["gemini"], "model", None)   # كأن لا نموذج افتراضي
    with pytest.raises(SystemExit, match="list_models.py"):
        llm.make_client()


def test_client_points_at_the_provider(monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-for-test")
    monkeypatch.setenv("MODEL_NAME", "some-model")
    client, model = llm.make_client()
    assert "generativelanguage.googleapis.com" in str(client.base_url)
    assert model == "some-model"
