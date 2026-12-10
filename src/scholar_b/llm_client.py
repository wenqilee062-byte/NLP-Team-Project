"""OpenAI-compatible LLM client with rate limiting, caching, and usage tracking.

Credentials are read strictly from environment variables or a gitignored ``.env``
file and are never written to logs, caches, or exception messages.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx


class LLMError(RuntimeError):
    """Sanitized LLM request error without exposing credentials or secrets."""

    def __init__(self, message: str, *, code: str = "llm_error") -> None:
        super().__init__(message)
        self.code = code


def load_dotenv(path: Path) -> dict[str, str]:
    """Read key=value lines literally without expanding shell expressions."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


@dataclass
class LLMConfig:
    base_url: str
    api_key: str
    model: str = "deepseek-chat"
    temperature: float = 0.0
    max_tokens: int = 1200
    rpm_limit: int = 10
    timeout_seconds: float = 60.0
    max_retries: int = 4
    offline: bool = False

    @classmethod
    def from_env(
        cls,
        project_root: Path | None = None,
        *,
        model: str | None = None,
        offline: bool = False,
    ) -> "LLMConfig":
        file_env = load_dotenv(project_root / ".env") if project_root else {}

        def get(name: str, default: str = "") -> str:
            if name in os.environ:
                return os.environ[name]
            return file_env.get(name, default)

        base_url = get("LLM_BASE_URL", "https://models.sjtu.edu.cn/api/v1").rstrip("/")
        api_key = get("LLM_API_KEY", "")
        chosen_model = model or get("LLM_MODEL", "deepseek-chat")
        rpm_raw = get("LLM_RPM_LIMIT", "10")
        try:
            rpm = max(1, int(rpm_raw))
        except ValueError:
            rpm = 10
        if not offline and not api_key:
            raise LLMError("LLM_API_KEY is not configured in environment or .env", code="missing_api_key")
        return cls(
            base_url=base_url,
            api_key=api_key,
            model=chosen_model,
            rpm_limit=rpm,
            offline=offline,
        )


class LLMClient:
    """Rate-limited, disk-cached OpenAI-compatible chat completion client."""

    def __init__(self, config: LLMConfig, cache_dir: Path) -> None:
        self.config = config
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.min_interval = (60.0 / max(1, config.rpm_limit)) + 0.35
        self._last_request_at: float = 0.0
        self._client = httpx.Client(timeout=config.timeout_seconds, follow_redirects=True)
        self.calls: int = 0
        self.cache_hits: int = 0
        self.prompt_tokens: int = 0
        self.completion_tokens: int = 0
        self.total_tokens: int = 0
        self.total_latency_seconds: float = 0.0
        self.events: list[dict[str, Any]] = []

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "LLMClient":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(UTC).isoformat().replace("+00:00", "Z")

    def _cache_key(self, messages: list[dict[str, str]], temperature: float, max_tokens: int) -> str:
        payload = json.dumps(
            {
                "model": self.config.model,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "messages": messages,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        tag: str = "chat",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        """Return ``{content, usage, from_cache, model, latency_seconds}``."""
        temp = self.config.temperature if temperature is None else temperature
        toks = self.config.max_tokens if max_tokens is None else max_tokens
        key = self._cache_key(messages, temp, toks)
        cache_file = self.cache_dir / f"{key}.json"

        if cache_file.is_file():
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            self.cache_hits += 1
            usage = cached.get("usage") or {}
            self.events.append({
                "timestamp": self._now_iso(),
                "tag": tag,
                "model": cached.get("model", self.config.model),
                "from_cache": True,
                "cache_key": key[:16],
                "usage": usage,
            })
            return {
                "content": cached["content"],
                "usage": usage,
                "from_cache": True,
                "model": cached.get("model", self.config.model),
                "latency_seconds": 0.0,
            }

        if self.config.offline:
            raise LLMError(f"Offline LLM cache miss for {tag} ({key[:12]})", code="llm_offline_miss")

        endpoint = f"{self.config.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": self.config.model,
            "messages": messages,
            "temperature": temp,
            "max_tokens": toks,
        }

        last_error: Exception | None = None
        for attempt in range(self.config.max_retries + 1):
            elapsed = time.monotonic() - self._last_request_at
            if self._last_request_at > 0 and elapsed < self.min_interval:
                time.sleep(self.min_interval - elapsed)
            started = time.monotonic()
            self._last_request_at = started
            try:
                response = self._client.post(endpoint, headers=headers, json=body)
            except httpx.RequestError as exc:
                last_error = LLMError(f"Network error contacting LLM endpoint: {type(exc).__name__}", code="llm_network")
                if attempt < self.config.max_retries:
                    time.sleep(min(2.0 ** (attempt + 1), 25.0))
                    continue
                raise last_error from None

            latency = round(time.monotonic() - started, 3)
            if response.status_code == 429 or 500 <= response.status_code <= 599:
                last_error = LLMError(f"LLM endpoint returned HTTP {response.status_code}", code=f"http_{response.status_code}")
                if attempt < self.config.max_retries:
                    retry_after = response.headers.get("Retry-After")
                    wait = float(retry_after) if retry_after and retry_after.isdigit() else min(8.0 * (attempt + 1), 35.0)
                    time.sleep(wait)
                    continue
                raise last_error

            if response.status_code != 200:
                raise LLMError(f"LLM endpoint returned HTTP {response.status_code}", code=f"http_{response.status_code}")

            data = response.json()
            choice = (data.get("choices") or [{}])[0]
            content = ((choice.get("message") or {}).get("content") or "").strip()
            usage = data.get("usage") or {}
            model_name = data.get("model") or self.config.model

            self.calls += 1
            self.prompt_tokens += int(usage.get("prompt_tokens") or 0)
            self.completion_tokens += int(usage.get("completion_tokens") or 0)
            self.total_tokens += int(usage.get("total_tokens") or 0)
            self.total_latency_seconds = round(self.total_latency_seconds + latency, 3)

            record = {
                "schema_version": 1,
                "created_at": self._now_iso(),
                "model": model_name,
                "tag": tag,
                "content": content,
                "usage": usage,
                "latency_seconds": latency,
            }
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.cache_dir, suffix=".tmp", delete=False) as tmp:
                tmp_path = Path(tmp.name)
                json.dump(record, tmp, ensure_ascii=False, indent=2)
            os.replace(tmp_path, cache_file)

            self.events.append({
                "timestamp": self._now_iso(),
                "tag": tag,
                "model": model_name,
                "from_cache": False,
                "cache_key": key[:16],
                "latency_seconds": latency,
                "usage": usage,
            })
            return {
                "content": content,
                "usage": usage,
                "from_cache": False,
                "model": model_name,
                "latency_seconds": latency,
            }

        raise last_error if last_error is not None else LLMError("LLM request failed", code="llm_failed")

    def stats(self) -> dict[str, Any]:
        return {
            "provider": "sjtu_zhiyuan" if "sjtu.edu.cn" in self.config.base_url else "openai_compatible",
            "base_url": self.config.base_url,
            "model_id": self.config.model,
            "llm_calls": self.calls,
            "llm_cache_hits": self.cache_hits,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "total_latency_seconds": self.total_latency_seconds,
        }
