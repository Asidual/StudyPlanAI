"""Tests for backends.model (HTTP payload, retry, num_ctx override). requests.post is mocked."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backends.model as model  # noqa: E402
from core.parsing import ModelOutputError  # noqa: E402

LESSON = {"title": "Reti neurali", "key_points": ["a", "b"]}
LESSON_TEXT = '{"title": "Reti neurali", "key_points": ["a", "b"]}'
CFG = {"backend": "ollama", "model": "test-model", "ollama_url": "http://localhost:11434", "num_ctx": 8192}


def fake_response(content: str) -> MagicMock:
    """Minimal stand-in for a requests.Response from Ollama's /api/chat."""
    r = MagicMock()
    r.raise_for_status.return_value = None
    r.json.return_value = {"message": {"role": "assistant", "content": content}}
    return r


def test_retry_succeeds_on_second_attempt(capsys):
    truncated = '{"title": "Reti neurali", "key_points": ["a",'
    with patch.object(model.requests, "post", side_effect=[fake_response(truncated), fake_response(LESSON_TEXT)]) as post:
        assert model.call_model(CFG, "prompt") == LESSON
    assert post.call_count == 2
    assert "[warn]" in capsys.readouterr().out
    for call in post.call_args_list:
        payload = call.kwargs["json"]
        assert payload["think"] is False
        assert payload["messages"][1]["content"] == "prompt"
        assert payload["options"]["num_ctx"] == 8192


def test_retry_gives_up_after_two_failures():
    truncated = '{"title": "Reti neurali", "key_points": ["a",'
    with patch.object(model.requests, "post", side_effect=[fake_response(truncated), fake_response(truncated)]) as post:
        with pytest.raises(ModelOutputError, match="truncated"):
            model.call_model(CFG, "prompt")
    assert post.call_count == 2


def test_num_ctx_override_replaces_config_value():
    with patch.object(model.requests, "post", return_value=fake_response(LESSON_TEXT)) as post:
        model.call_model(CFG, "prompt", num_ctx=16384)
    assert post.call_args.kwargs["json"]["options"]["num_ctx"] == 16384


def test_lmstudio_payload_uses_openai_shape():
    cfg = {"backend": "lmstudio", "model": "m", "lmstudio_url": "http://localhost:1234/"}
    r = MagicMock()
    r.raise_for_status.return_value = None
    r.json.return_value = {"choices": [{"message": {"content": LESSON_TEXT}}]}
    with patch.object(model.requests, "post", return_value=r) as post:
        assert model.call_model(cfg, "prompt") == LESSON
    assert post.call_args.args[0] == "http://localhost:1234/v1/chat/completions"
    assert post.call_args.kwargs["json"]["response_format"] == {"type": "json_object"}


def test_unknown_backend_raises_value_error():
    with pytest.raises(ValueError, match="Unknown backend"):
        model.request_model({"backend": "nope", "model": "m"}, "prompt")


def test_local_model_client_delegates_to_call_model():
    client = model.LocalModelClient(CFG)
    with patch.object(model, "call_model", return_value={"ok": True}) as cm:
        assert client.complete_json("p", num_ctx=123) == {"ok": True}
    cm.assert_called_once_with(CFG, "p", num_ctx=123)
