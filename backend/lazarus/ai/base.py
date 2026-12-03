"""Abstract AI provider interface."""
from __future__ import annotations

import abc
import asyncio
import logging
import re
import time
from typing import Any

logger = logging.getLogger(__name__)


# Used when LAZARUS_AI_MODEL is empty. Chosen by calling it with a free-tier key on 2026-12-03:
# gemini-4-hydrogen works but allows only 20 requests/day free (one pipeline run needs ~20).
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"



def _reason(exc: Exception | None, api_key: str) -> str:
    """One redacted line saying why the provider failed (e.g. a 503 overload), for the job error."""
    from lazarus.security import redact
    if exc is None:
        return "no response"
    if isinstance(exc, asyncio.TimeoutError):
        return "timed out"
    line = (str(exc).strip().splitlines() or [type(exc).__name__])[0]
    return redact(line, (api_key,))[:200]

class AIProviderError(Exception):
    """Raised when an AI provider call fails after all retries."""


class AIQuotaError(AIProviderError):
    """The provider rejected the call for quota reasons.

    daily=True means waiting a few seconds will not help (the allowance resets in
    hours); callers must fail the stage with this message instead of retrying."""

    def __init__(self, message: str, daily: bool, retry_after_s: float | None = None) -> None:
        super().__init__(message)
        self.daily = daily
        self.retry_after_s = retry_after_s


_RETRY_IN_RE = re.compile(r"retry in (?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", re.I)


def parse_quota_error(message: str, model: str) -> AIQuotaError:
    """Turn a provider 429 text into a short, key-free explanation."""
    daily = "PerDay" in message or "per day" in message.lower()
    m = _RETRY_IN_RE.search(message)
    wait = None
    if m and any(m.groups()):
        h, mi, sec = (float(g) if g else 0.0 for g in m.groups())
        wait = h * 3600 + mi * 60 + sec
    limit = re.search(r"limit: (\d+)", message)
    scope = "daily" if daily else "per-minute"
    text = "%s quota exceeded for model %s%s." % (scope.capitalize(), model,
                                                  " (limit %s)" % limit.group(1) if limit else "")
    if wait is not None:
        text += " Provider says retry in %s." % (("%.0f s" % wait) if wait < 120 else "%.1f h" % (wait / 3600))
    if daily:
        text += " Use another model (LAZARUS_AI_MODEL), a billed key, or deterministic/replay mode."
    return AIQuotaError(text, daily=daily, retry_after_s=wait)


class AIProvider(abc.ABC):
    """Base class for AI provider implementations."""

    @abc.abstractmethod
    async def complete_text(
        self,
        prompt: str,
        *,
        max_retries: int = 3,
        timeout_s: float = 60.0,
    ) -> str:
        """Send a text prompt and return the model's response as a string."""

    @abc.abstractmethod
    async def complete_json(
        self,
        prompt: str,
        *,
        max_retries: int = 3,
        timeout_s: float = 60.0,
    ) -> Any:
        """Send a prompt and return a parsed JSON object."""

    @property
    @abc.abstractmethod
    def model_name(self) -> str:
        """Return the model identifier string."""


class GeminiProvider(AIProvider):
    """Google Gemini provider via google-genai SDK."""

    MAX_QUOTA_WAIT_S = 90.0     # longest per-minute-quota wait we will sit through

    def __init__(self, api_key: str, model: str = DEFAULT_GEMINI_MODEL, max_rpm: int = 0) -> None:
        self._api_key = api_key
        self._model = model or DEFAULT_GEMINI_MODEL
        self._client: Any = None
        self._min_interval = 60.0 / max_rpm if max_rpm > 0 else 0.0
        self._next_slot = 0.0
        self._slot_lock: asyncio.Lock | None = None

    async def _throttle(self) -> None:
        """Client-side requests-per-minute limit (LAZARUS_AI_MAX_RPM); 0 disables it."""
        if not self._min_interval:
            return
        if self._slot_lock is None:
            self._slot_lock = asyncio.Lock()
        async with self._slot_lock:
            wait = self._next_slot - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._next_slot = time.monotonic() + self._min_interval

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                import google.generativeai as genai  # type: ignore[import]
                genai.configure(api_key=self._api_key)
                self._client = genai.GenerativeModel(self._model)
            except ImportError as exc:
                raise AIProviderError(
                    "google-generativeai package not installed. "
                    "Run: pip install google-generativeai"
                ) from exc
        return self._client

    async def complete_text(
        self,
        prompt: str,
        *,
        max_retries: int = 3,
        timeout_s: float = 60.0,
        json_mode: bool = False,
    ) -> str:
        client = self._get_client()
        extra = {"generation_config": {"response_mime_type": "application/json"}} if json_mode else {}
        last_exc: Exception | None = None
        for attempt in range(max_retries):
            await self._throttle()
            try:
                loop = asyncio.get_running_loop()
                # retry=None: surface 429s immediately instead of the SDK silently backing off
                # until our timeout fires and the failure looks like a hang.
                response = await asyncio.wait_for(
                    loop.run_in_executor(None, lambda: client.generate_content(
                        prompt, request_options={"retry": None, "timeout": timeout_s}, **extra)),
                    timeout=timeout_s + 5,
                )
                return response.text
            except asyncio.TimeoutError as exc:
                last_exc = exc
                logger.warning("Gemini timeout on attempt %d/%d", attempt + 1, max_retries)
            except Exception as exc:
                text = str(exc)
                if "429" in text or "quota" in text.lower() or type(exc).__name__ == "ResourceExhausted":
                    quota = parse_quota_error(text, self._model)
                    logger.warning("Gemini quota error on attempt %d/%d: %s", attempt + 1, max_retries, quota)
                    wait = quota.retry_after_s
                    if quota.daily or wait is None or wait > self.MAX_QUOTA_WAIT_S or attempt == max_retries - 1:
                        raise quota from exc
                    await asyncio.sleep(wait + 1)
                    last_exc = quota
                    continue
                last_exc = exc
                logger.warning("Gemini error on attempt %d/%d: %s", attempt + 1, max_retries, text[:300])
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
        raise AIProviderError(f"Gemini failed after {max_retries} attempts: {_reason(last_exc, self._api_key)}") from last_exc

    async def complete_json(
        self,
        prompt: str,
        *,
        max_retries: int = 3,
        timeout_s: float = 60.0,
    ) -> Any:
        import json
        text = await self.complete_text(prompt, max_retries=max_retries, timeout_s=timeout_s, json_mode=True)
        text = text.strip()
        if text.startswith("```"):          # defensive: some models fence even in JSON mode
            lines = text.splitlines()
            end = len(lines) - 1 if lines[-1].strip() == "```" else len(lines)
            text = "\n".join(lines[1:end])
        # strict=False: code snippets contain raw newlines/tabs inside JSON strings.
        return json.loads(text, strict=False)

    @property
    def model_name(self) -> str:
        return self._model


class OpenAIProvider(AIProvider):
    """OpenAI provider via official openai SDK."""

    def __init__(self, api_key: str, model: str = "gpt-4o-mini") -> None:
        self._api_key = api_key
        self._model = model or "gpt-4o-mini"
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                from openai import AsyncOpenAI  # type: ignore[import]
                self._client = AsyncOpenAI(api_key=self._api_key)
            except ImportError as exc:
                raise AIProviderError(
                    "openai package not installed. Run: pip install openai"
                ) from exc
        return self._client

    async def complete_text(
        self,
        prompt: str,
        *,
        max_retries: int = 3,
        timeout_s: float = 60.0,
    ) -> str:
        client = self._get_client()
        last_exc: Exception | None = None
        for attempt in range(max_retries):
            try:
                response = await asyncio.wait_for(
                    client.chat.completions.create(
                        model=self._model,
                        messages=[{"role": "user", "content": prompt}],
                    ),
                    timeout=timeout_s,
                )
                return response.choices[0].message.content or ""
            except asyncio.TimeoutError as exc:
                last_exc = exc
                logger.warning("OpenAI timeout on attempt %d/%d", attempt + 1, max_retries)
            except Exception as exc:
                last_exc = exc
                logger.warning("OpenAI error on attempt %d/%d: %s", attempt + 1, max_retries, exc)
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
        raise AIProviderError(f"OpenAI failed after {max_retries} attempts: {_reason(last_exc, self._api_key)}") from last_exc

    async def complete_json(
        self,
        prompt: str,
        *,
        max_retries: int = 3,
        timeout_s: float = 60.0,
    ) -> Any:
        import json
        text = await self.complete_text(prompt, max_retries=max_retries, timeout_s=timeout_s)
        text = text.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            start = 1
            end = len(lines)
            if lines[-1].strip() == "```":
                end = len(lines) - 1
            text = "\n".join(lines[start:end])
        return json.loads(text)

    @property
    def model_name(self) -> str:
        return self._model


def build_provider(provider_name: str, api_key: str, model: str, max_rpm: int = 0) -> AIProvider:
    """Factory: build an AIProvider from configuration."""
    name = provider_name.lower()
    if name == "gemini":
        return GeminiProvider(api_key=api_key, model=model, max_rpm=max_rpm)
    if name in ("openai", "gpt"):
        return OpenAIProvider(api_key=api_key, model=model)
    raise ValueError(f"Unknown AI provider: {provider_name!r}. Supported: gemini, openai")
