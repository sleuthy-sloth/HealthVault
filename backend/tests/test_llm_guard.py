"""Local-host guard + Ollama client behavior with a mocked transport."""
from __future__ import annotations

import httpx
import pytest

from app.config import CloudEgressError, Settings, assert_local_url, is_local_host
from app.services.llm import OllamaClient, extract_json


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:11434",
        "http://localhost:11434",
        "http://[::1]:11434",
        "http://100.64.1.5:11434",
        "http://100.100.5.20:8000",
        "http://192.168.1.4:11434",
        "http://10.0.0.2:11434",
        "http://172.16.1.9:11434",
    ],
)
def test_local_urls_allowed(url):
    assert_local_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://api.openai.com/v1",
        "https://api.anthropic.com/v1/messages",
        "http://example.org:11434",
        "http://8.8.8.8:11434",
        "ftp://127.0.0.1",
    ],
)
def test_remote_urls_blocked(url):
    with pytest.raises(CloudEgressError):
        assert_local_url(url)


def test_is_local_host_tailscale_and_public():
    assert is_local_host("100.64.0.1") is True
    assert is_local_host("100.127.255.254") is True
    assert is_local_host("100.128.0.1") is False  # outside Tailscale CGNAT
    assert is_local_host("api.openai.com") is False
    assert is_local_host(None) is False


def test_client_rejects_remote_base_url():
    s = Settings(ollama_base_url="https://api.openai.com")
    with pytest.raises(CloudEgressError):
        OllamaClient(s)


def test_chat_and_embed_with_mock_transport():
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/api/chat":
            return httpx.Response(200, json={"message": {"content": '{"ok": true}'}})
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [[0.1, 0.2], [0.3, 0.4]]})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": []})
        return httpx.Response(404)

    s = Settings(ollama_base_url="http://127.0.0.1:11434")
    http = httpx.Client(base_url=s.ollama_base_url, transport=httpx.MockTransport(handler))
    client = OllamaClient(s, client=http)
    try:
        assert client.available() is True
        assert client.chat_json("hello") == {"ok": True}
        assert client.embed(["hello", "world"]) == [[0.1, 0.2], [0.3, 0.4]]
    finally:
        client.close()

    assert requests, "expected mocked calls"
    assert all(r.url.host == "127.0.0.1" for r in requests)


def test_embed_falls_back_to_legacy_endpoint():
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/api/embed":
            return httpx.Response(404)
        if request.url.path == "/api/embeddings":
            return httpx.Response(200, json={"embedding": [0.5, 0.5]})
        return httpx.Response(404)

    s = Settings(ollama_base_url="http://127.0.0.1:11434")
    http = httpx.Client(base_url=s.ollama_base_url, transport=httpx.MockTransport(handler))
    client = OllamaClient(s, client=http)
    try:
        assert client.embed(["x"]) == [[0.5, 0.5]]
    finally:
        client.close()
    assert paths == ["/api/embed", "/api/embeddings"]


def test_extract_json_handles_code_fences_and_prose():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Here you go: {"a": 2} trailing') == {"a": 2}
    with pytest.raises(ValueError):
        extract_json("no json here")
