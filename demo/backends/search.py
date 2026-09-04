"""Web search backends for the optional Researcher role.

The API key is read ONLY from the environment variable STUDYPLAN_SEARCH_API_KEY, never from
config.json, so config.example.json stays publishable and a secret cannot be committed by accident.
"""

from typing import Mapping, Protocol

import requests

ENV_KEY = "STUDYPLAN_SEARCH_API_KEY"


class SearchError(RuntimeError):
    """The search API could not be reached or returned an unusable reply."""


class SearchClient(Protocol):
    name: str

    def search(self, query: str, max_results: int) -> list[dict]:
        """Return [{"title": str, "url": str, "snippet": str}, ...] for one query."""
        ...


class TavilySearch:
    """Tavily REST API (https://docs.tavily.com). One POST per query; excerpts come back as 'content'."""

    name = "tavily"
    URL = "https://api.tavily.com/search"

    def __init__(self, api_key: str, timeout: int = 30):
        self.api_key = api_key
        self.timeout = timeout

    def search(self, query: str, max_results: int) -> list[dict]:
        payload = {
            "query": query,
            "max_results": max_results,
            "search_depth": "basic",
            "include_answer": False,
            "include_raw_content": False,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            r = requests.post(self.URL, json=payload, headers=headers, timeout=self.timeout)
            r.raise_for_status()
            data = r.json()
        except (requests.RequestException, ValueError) as e:
            raise SearchError(f"tavily: {e}") from e
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list):
            raise SearchError("tavily: reply has no 'results' list")
        out = []
        for item in results:
            if not isinstance(item, dict):
                continue
            out.append({
                "title": str(item.get("title", "")),
                "url": str(item.get("url", "")),
                "snippet": str(item.get("content", "")),
            })
        return out


PROVIDERS = {"tavily": TavilySearch}


def make_search_client(cfg: dict, environ: Mapping[str, str]) -> "SearchClient | None":
    """Build the configured provider, or return None when no API key is set (researcher skipped)."""
    key = environ.get(ENV_KEY, "").strip()
    if not key:
        return None
    search_cfg = cfg.get("search") or {}
    provider = str(search_cfg.get("provider", "tavily")).lower()
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown search provider '{provider}'. Known: {', '.join(PROVIDERS)}")
    return PROVIDERS[provider](key, timeout=search_cfg.get("timeout_seconds", 30))
