"""Local model backends: Ollama (default) or LM Studio. Both return JSON-only replies."""

import requests

from core.parsing import ModelOutputError, extract_json

SYSTEM_PROMPT = "You are a precise assistant. You always answer with valid JSON only."


def call_model(cfg: dict, prompt: str, *, num_ctx: int | None = None) -> dict:
    """Send a prompt to the configured backend and return the parsed JSON reply.

    Retries the same prompt once if the reply cannot be parsed (e.g. truncated output).
    `num_ctx` overrides config.json -> num_ctx for this call (Ollama only).
    """
    for attempt in (1, 2):
        content = request_model(cfg, prompt, num_ctx=num_ctx)
        try:
            return extract_json(content)
        except ModelOutputError as e:
            if attempt == 2:
                raise
            print(f"[warn] {str(e).splitlines()[0]} Retrying once...")


def request_model(cfg: dict, prompt: str, *, num_ctx: int | None = None) -> str:
    """Send a prompt to the configured local backend and return the raw text reply."""
    backend = cfg.get("backend", "ollama").lower()
    timeout = cfg.get("timeout_seconds", 600)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]

    if backend == "ollama":
        url = f"{cfg['ollama_url'].rstrip('/')}/api/chat"
        payload = {
            "model": cfg["model"],
            "messages": messages,
            "format": "json",
            "stream": False,
            # Thinking is on by default for gemma4 and can eat most of num_ctx,
            # truncating the JSON reply. Keep it off unless the user opts in.
            "think": cfg.get("think", False),
            "options": {
                "temperature": cfg.get("temperature", 0.4),
                "num_ctx": num_ctx if num_ctx is not None else cfg.get("num_ctx", 8192),
            },
        }
        r = requests.post(url, json=payload, timeout=timeout)
        r.raise_for_status()
        return r.json()["message"]["content"]

    if backend == "lmstudio":
        url = f"{cfg['lmstudio_url'].rstrip('/')}/v1/chat/completions"
        payload = {
            "model": cfg["model"],
            "messages": messages,
            "temperature": cfg.get("temperature", 0.4),
            "response_format": {"type": "json_object"},
            "stream": False,
        }
        r = requests.post(url, json=payload, timeout=timeout)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]

    raise ValueError(f"Unknown backend '{backend}'. Use 'ollama' or 'lmstudio'.")


class LocalModelClient:
    """Object form of call_model, so the pipeline depends on an interface, not on a dict."""

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def complete_json(self, prompt: str, *, num_ctx: int | None = None) -> dict:
        return call_model(self.cfg, prompt, num_ctx=num_ctx)
