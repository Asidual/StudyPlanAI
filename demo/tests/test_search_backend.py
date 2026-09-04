"""Tests for backends.search: Tavily request/response mapping and the env-var-only key policy."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backends.search as search  # noqa: E402

TAVILY_REPLY = {
    "query": "q",
    "results": [
        {"title": "Intro to ML", "url": "https://example.org/ml", "content": "Long excerpt...", "score": 0.9},
        {"title": "Trees", "url": "https://example.org/trees", "content": "Another excerpt", "score": 0.8},
        "garbage entry",
    ],
}


def fake_response(payload, status_ok=True):
    r = MagicMock()
    if status_ok:
        r.raise_for_status.return_value = None
    else:
        r.raise_for_status.side_effect = requests.HTTPError("401 Unauthorized")
    r.json.return_value = payload
    return r


def test_env_key_name():
    assert search.ENV_KEY == "STUDYPLAN_SEARCH_API_KEY"


def test_no_key_means_no_client():
    assert search.make_search_client({}, {}) is None
    assert search.make_search_client({}, {"STUDYPLAN_SEARCH_API_KEY": "   "}) is None


def test_key_in_config_is_ignored():
    """The key must come from the environment only, never from config.json."""
    cfg = {"search": {"provider": "tavily", "api_key": "leaked"}}
    assert search.make_search_client(cfg, {}) is None


def test_key_in_env_builds_tavily_client_with_config_timeout():
    cfg = {"search": {"provider": "tavily", "timeout_seconds": 12}}
    client = search.make_search_client(cfg, {"STUDYPLAN_SEARCH_API_KEY": "k"})
    assert isinstance(client, search.TavilySearch)
    assert client.name == "tavily"
    assert client.timeout == 12


def test_default_provider_is_tavily_and_unknown_rejected():
    assert isinstance(search.make_search_client({}, {"STUDYPLAN_SEARCH_API_KEY": "k"}), search.TavilySearch)
    with pytest.raises(ValueError, match="Unknown search provider"):
        search.make_search_client({"search": {"provider": "bing"}}, {"STUDYPLAN_SEARCH_API_KEY": "k"})


def test_tavily_request_shape_and_result_mapping():
    client = search.TavilySearch("secret", timeout=7)
    with patch.object(search.requests, "post", return_value=fake_response(TAVILY_REPLY)) as post:
        results = client.search("ml overview", 5)
    assert post.call_args.args[0] == "https://api.tavily.com/search"
    kw = post.call_args.kwargs
    assert kw["headers"]["Authorization"] == "Bearer secret"
    assert kw["json"]["query"] == "ml overview"
    assert kw["json"]["max_results"] == 5
    assert kw["json"]["include_raw_content"] is False
    assert kw["timeout"] == 7
    assert "secret" not in str(kw["json"])  # key travels in the header only
    assert results == [
        {"title": "Intro to ML", "url": "https://example.org/ml", "snippet": "Long excerpt..."},
        {"title": "Trees", "url": "https://example.org/trees", "snippet": "Another excerpt"},
    ]


def test_tavily_http_error_becomes_search_error():
    client = search.TavilySearch("k")
    with patch.object(search.requests, "post", return_value=fake_response({}, status_ok=False)):
        with pytest.raises(search.SearchError, match="401"):
            client.search("q", 3)


def test_tavily_connection_error_becomes_search_error():
    """A dead search API must not be confused with a dead model server."""
    client = search.TavilySearch("k")
    with patch.object(search.requests, "post", side_effect=requests.ConnectionError("boom")):
        with pytest.raises(search.SearchError):
            client.search("q", 3)


def test_tavily_reply_without_results_list_is_search_error():
    client = search.TavilySearch("k")
    with patch.object(search.requests, "post", return_value=fake_response({"error": "quota"})):
        with pytest.raises(search.SearchError, match="results"):
            client.search("q", 3)
