"""Pluggable LLM providers. No paid key is needed: the default is 'none' (rule-based fallback),
'ollama' runs a local model, and 'openai' talks to any OpenAI-compatible endpoint
(LM Studio, vLLM, or an approved free tier) via env vars.

    TAM_LLM_PROVIDER = none | ollama | openai
    OLLAMA_HOST      = http://localhost:11434      OLLAMA_MODEL = qwen2.5:7b-instruct
    OPENAI_BASE_URL  = http://localhost:1234/v1    OPENAI_API_KEY = ...   OPENAI_MODEL = ...
"""
from __future__ import annotations

import json
import os
import re
from typing import Optional

import requests

TIMEOUT = float(os.environ.get("TAM_LLM_TIMEOUT", 60))


class LLMUnavailable(RuntimeError):
    pass


class Provider:
    name = "none"
    available = False

    def chat(self, system: str, user: str, json_mode: bool = False) -> str:
        raise LLMUnavailable("No LLM provider configured (TAM_LLM_PROVIDER=none).")

    def chat_json(self, system: str, user: str) -> dict:
        raw = self.chat(system, user, json_mode=True)
        m = re.search(r"\{.*\}", raw, re.S)
        if not m:
            raise ValueError(f"LLM did not return JSON: {raw[:200]}")
        return json.loads(m.group(0))

    def label(self) -> str:
        return "Rule-based (no LLM)"


class OllamaProvider(Provider):
    name = "ollama"

    def __init__(self):
        self.host = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
        self.model = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b-instruct")
        self.available = True

    def chat(self, system, user, json_mode=False):
        body = {"model": self.model, "stream": False, "options": {"temperature": 0},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if json_mode:
            body["format"] = "json"
        try:
            r = requests.post(f"{self.host}/api/chat", json=body, timeout=TIMEOUT)
            r.raise_for_status()
            return r.json()["message"]["content"]
        except Exception as e:
            raise LLMUnavailable(f"Ollama at {self.host} unavailable: {e}") from e

    def label(self):
        return f"Ollama · {self.model} (local)"


class OpenAICompatProvider(Provider):
    name = "openai"

    def __init__(self):
        self.base = os.environ.get("OPENAI_BASE_URL", "http://localhost:1234/v1").rstrip("/")
        self.key = os.environ.get("OPENAI_API_KEY", "not-needed")
        self.model = os.environ.get("OPENAI_MODEL", "local-model")
        self.available = True

    def chat(self, system, user, json_mode=False):
        body = {"model": self.model, "temperature": 0,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        try:
            r = requests.post(f"{self.base}/chat/completions", json=body, timeout=TIMEOUT,
                              headers={"Authorization": f"Bearer {self.key}"})
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
        except Exception as e:
            raise LLMUnavailable(f"OpenAI-compatible endpoint {self.base} unavailable: {e}") from e

    def label(self):
        return f"{self.model} @ {self.base}"


def get_provider(name: Optional[str] = None) -> Provider:
    name = (name or os.environ.get("TAM_LLM_PROVIDER", "none")).lower()
    return {"ollama": OllamaProvider, "openai": OpenAICompatProvider}.get(name, Provider)()
