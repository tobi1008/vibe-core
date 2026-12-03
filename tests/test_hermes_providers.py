import pytest

import builder_core
import hermes_providers


@pytest.fixture
def logs(monkeypatch):
    lines = []
    monkeypatch.setattr(builder_core, "write_log", lambda app, msg: lines.append(msg))
    return lines


class Resp:
    def __init__(self, code, data):
        self.status_code, self._data = code, data

    def json(self):
        return self._data


def test_list_providers_reads_hermes_picker(monkeypatch, tmp_path):
    rows = [{"slug": "nous", "name": "Nous Portal", "models": ["a/b"], "total": 69, "is_current": True},
            {"slug": "empty", "name": "Empty", "models": [], "total": 0, "is_current": False}]
    seen = []
    monkeypatch.setattr(hermes_providers, "CACHE_FILE", str(tmp_path / "p.json"))
    monkeypatch.setattr(hermes_providers, "_run_bridge", lambda env: seen.append(env) or rows)
    assert [p["slug"] for p in hermes_providers.list_providers()] == ["nous"]
    assert seen == [{"VIBE_HB_MODE": "providers"}]
    hermes_providers.list_providers()
    assert len(seen) == 1  # dùng bộ đệm


def test_list_providers_uses_last_good_list_when_hermes_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(hermes_providers, "CACHE_FILE", str(tmp_path / "p.json"))
    monkeypatch.setattr(hermes_providers, "_run_bridge", lambda env: [{"slug": "nous", "name": "N", "models": ["x/y"], "total": 1}])
    hermes_providers.list_providers()

    def boom(env):
        raise hermes_providers.HermesProviderError("hermes lỗi")
    monkeypatch.setattr(hermes_providers, "_run_bridge", boom)
    monkeypatch.setattr(hermes_providers, "_providers", {"at": 0.0, "rows": []})
    assert hermes_providers.list_providers(force=True)[0]["slug"] == "nous"  # đọc từ file đệm


def test_complete_uses_hermes_credentials_without_leaking_key(monkeypatch):
    monkeypatch.setattr(hermes_providers, "_run_bridge", lambda env: {
        "provider": "anthropic", "api_mode": "anthropic_messages", "base_url": "https://api.anthropic.com",
        "api_key": "sk-ant-SECRET"})
    sent = []

    def post(url, headers=None, json=None, timeout=None):
        sent.append((url, headers, json))
        return Resp(200, {"content": [{"type": "text", "text": "ok"}]})
    monkeypatch.setattr(hermes_providers.byo_ai.requests, "post", post)
    assert hermes_providers.complete("anthropic", "claude-haiku-5-5", "hi") == "ok"
    url, headers, body = sent[0]
    assert url == "https://api.anthropic.com/v1/messages" and headers["x-api-key"] == "sk-ant-SECRET"
    assert body["model"] == "claude-haiku-5-5" and "tools" not in body

    monkeypatch.setattr(hermes_providers.byo_ai.requests, "post",
                        lambda *a, **k: Resp(401, {"error": {"message": "invalid key sk-ant-SECRET"}}))
    with pytest.raises(hermes_providers.HermesProviderError) as e:
        hermes_providers.complete("anthropic", "claude-haiku-5-5", "hi")
    assert "SECRET" not in str(e.value) and "anthropic" not in hermes_providers._credentials


def test_provider_prompt_falls_back_to_free_gateway(monkeypatch, logs):
    def fail(*a, **k):
        raise hermes_providers.HermesProviderError("commandcode/x: HTTP 401")
    monkeypatch.setattr(hermes_providers, "complete", fail)
    monkeypatch.setattr(builder_core, "run_hermes_prompt", lambda prompt, **kw: "từ gateway")
    assert builder_core.call_ai_prompt("hi", ai_provider="hermes:commandcode", preferred_model="x") == "từ gateway"
    assert any("401" in line for line in logs)
