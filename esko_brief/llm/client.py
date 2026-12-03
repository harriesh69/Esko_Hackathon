"""The single door to any LLM (CLAUDE.md rule 6).

complete_json(task, system, parts, schema, prompt_version) -> (validated pydantic object, meta)

* Disk cache in cache/llm, keyed by provider + model + prompt version + system + parts (images hashed) + schema.
* OFFLINE=1: only the cache is read.
* One automatic retry when the response is not valid against the schema, then LLMError.
* A refusal, a truncated response, a missing key, an offline cache miss or an API error raise LLMUnavailable.
  Callers turn that into a warning and keep their deterministic result - nothing is guessed.
* Live calls are metered in cache/llm/spend.json and stop at LLM_BUDGET_USD (default 1.00).

LLMs here classify and explain. They never produce numbers used in the brief.
"""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import anthropic
from pydantic import BaseModel, ValidationError

from esko_brief.config import Settings, get_settings

MAX_TOKENS = 8000
EFFORT = {"classify": "low", "vision": "low", "reason": "medium"}

# USD per million tokens (input, output), standard paid tier, read from the providers' pricing pages on
# 2026-12-02. Gemini 3.6 / 3.8 Flash use the higher rate announced from 2027-01-01, so recorded spend is an
# upper-bound estimate. Unknown models are priced high on purpose so the budget guard stays conservative.
PRICES = {
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-haiku-5-5": (0.1, 0.5),
    "gemini-3.1-flash-lite": (0.25, 1.5),
    "gemini-3.5-flash-lite": (0.3, 2.5),
    "gemini-3.6-flash": (1.5, 7.5),
    "gemini-3.8-flash": (1.5, 7.5),
    "gemini-4-hydrogen": (1.5, 7.5),
    "gemini-4-neon": (3.0, 15.0),
    "gemini-4-argon": (4.0, 20.0),
    "gemini-4-carbon": (4.0, 20.0),
}
UNKNOWN_PRICE = (15.0, 75.0)

GEMINI_BLOCKED = {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "IMAGE_SAFETY"}


class LLMUnavailable(Exception):
    """No usable answer: the caller must carry on without the LLM."""


class LLMError(LLMUnavailable):
    """The model answered, but not in the required shape (after one retry)."""


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class Image:
    png: bytes


Part = Text | Image


@dataclass
class ProviderResult:
    text: str
    stop_reason: str | None
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Meta:
    model: str
    cached: bool
    cost_usd: float = 0.0


class Provider(Protocol):
    def complete(
        self, model: str, system: str, parts: list[Part], schema: dict, effort: str
    ) -> ProviderResult: ...


class AnthropicProvider:
    def __init__(self, api_key: str):
        self._client = anthropic.Anthropic(api_key=api_key)

    def complete(self, model, system, parts, schema, effort) -> ProviderResult:
        content = []
        for p in parts:
            if isinstance(p, Text):
                content.append({"type": "text", "text": p.text})
            else:
                data = base64.standard_b64encode(p.png).decode("ascii")
                content.append(
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}
                )
        try:
            r = self._client.messages.create(
                model=model,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": content}],
                output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            )
        except anthropic.APIStatusError as exc:  # report type and status only, never request details
            raise LLMUnavailable(f"API error {type(exc).__name__} (HTTP {exc.status_code})") from None
        except anthropic.APIConnectionError:
            raise LLMUnavailable("could not connect to the API") from None
        text = "".join(b.text for b in r.content if b.type == "text")
        return ProviderResult(text, r.stop_reason, r.usage.input_tokens, r.usage.output_tokens)


class OpenAIProvider:
    """Same interface through the OpenAI SDK. Untested: no key was available."""

    def __init__(self, api_key: str):
        import openai

        self._openai = openai
        self._client = openai.OpenAI(api_key=api_key)

    def complete(self, model, system, parts, schema, effort) -> ProviderResult:
        content = []
        for p in parts:
            if isinstance(p, Text):
                content.append({"type": "text", "text": p.text})
            else:
                url = "data:image/png;base64," + base64.standard_b64encode(p.png).decode("ascii")
                content.append({"type": "image_url", "image_url": {"url": url}})
        try:
            r = self._client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": content}],
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "answer", "schema": schema, "strict": True},
                },
            )
        except self._openai.OpenAIError as exc:
            raise LLMUnavailable(f"API error {type(exc).__name__}") from None
        choice = r.choices[0]
        stop = "refusal" if getattr(choice.message, "refusal", None) else choice.finish_reason
        usage = r.usage
        return ProviderResult(
            choice.message.content or "",
            "max_tokens" if stop == "length" else stop,
            getattr(usage, "prompt_tokens", 0),
            getattr(usage, "completion_tokens", 0),
        )


class GeminiProvider:
    """Google Gemini through the google-genai SDK, with a JSON-schema response format."""

    def __init__(self, api_key: str):
        from google import genai

        self._client = genai.Client(api_key=api_key)

    def complete(self, model, system, parts, schema, effort) -> ProviderResult:
        from google.genai import errors, types

        contents = [
            types.Part.from_text(text=p.text)
            if isinstance(p, Text)
            else types.Part.from_bytes(data=p.png, mime_type="image/png")
            for p in parts
        ]
        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=schema,
            max_output_tokens=MAX_TOKENS,
        )
        if model.startswith(("gemini-3", "gemini-4")):  # thinking_level exists from Gemini 3 on
            config.thinking_config = types.ThinkingConfig(thinking_level=effort)
        try:
            r = self._client.models.generate_content(model=model, contents=contents, config=config)
        except errors.APIError as exc:  # report code and status only, never request details
            raise LLMUnavailable(f"API error HTTP {exc.code} {exc.status}") from None
        except Exception as exc:  # noqa: BLE001 - transport errors: name only, then degrade
            raise LLMUnavailable(f"could not call the API ({type(exc).__name__})") from None

        usage = r.usage_metadata
        n_in = (usage.prompt_token_count or 0) if usage else 0
        n_out = (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0) if usage else 0
        if r.prompt_feedback and r.prompt_feedback.block_reason:
            return ProviderResult("", "refusal", n_in, n_out)
        if not r.candidates:
            return ProviderResult("", "refusal", n_in, n_out)
        reason = r.candidates[0].finish_reason
        name = getattr(reason, "name", str(reason))
        stop = "max_tokens" if name == "MAX_TOKENS" else "refusal" if name in GEMINI_BLOCKED else "end_turn"
        return ProviderResult(r.text or "", stop, n_in, n_out)


class LLMClient:
    def __init__(self, settings: Settings | None = None, provider: Provider | None = None):
        self.settings = settings or get_settings()
        self._provider = provider
        self.cache_dir = Path(self.settings.cache_dir)
        self.calls = 0
        self.cache_hits = 0
        self.spent_this_run = 0.0

    # -------------------------------------------------------------------------------------- budget ledger

    @property
    def _ledger(self) -> Path:
        return self.cache_dir / "spend.json"

    def total_spent(self) -> float:
        try:
            return float(json.loads(self._ledger.read_text(encoding="utf-8"))["usd"])
        except (OSError, ValueError, KeyError):
            return 0.0

    def _record(self, cost: float) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._ledger.write_text(json.dumps({"usd": round(self.total_spent() + cost, 6)}), encoding="utf-8")
        self.spent_this_run += cost

    # --------------------------------------------------------------------------------------------- calls

    def model_for(self, task: str) -> str:
        model = self.settings.model_for(task)
        if not model:
            raise LLMUnavailable(f"set LLM_MODEL_{task.upper()} for provider '{self.settings.llm_provider}'")
        return model

    def _key(self, model, system, parts, schema, prompt_version) -> str:
        payload = {
            "provider": self.settings.llm_provider,
            "model": model,
            "prompt_version": prompt_version,
            "system": system,
            "parts": [
                p.text if isinstance(p, Text) else "image:" + hashlib.sha256(p.png).hexdigest() for p in parts
            ],
            "schema": schema,
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()

    def _provider_or_raise(self) -> Provider:
        if self._provider is not None:
            return self._provider
        s = self.settings
        if not s.has_api_key():
            raise LLMUnavailable(f"no API key for provider '{s.llm_provider}' (add it to .env)")
        adapter = {"anthropic": AnthropicProvider, "openai": OpenAIProvider, "gemini": GeminiProvider}
        self._provider = adapter[s.llm_provider](s.api_key().get_secret_value())
        return self._provider

    def complete_json(
        self, task: str, system: str, parts: list[Part], schema: type[BaseModel], prompt_version: str
    ) -> tuple[BaseModel, Meta]:
        model = self.model_for(task)
        json_schema = anthropic.transform_schema(schema)
        path = self.cache_dir / f"{self._key(model, system, parts, json_schema, prompt_version)}.json"

        if path.exists():
            try:
                cached = json.loads(path.read_text(encoding="utf-8"))
                obj = schema.model_validate_json(cached["response"])
                self.cache_hits += 1
                return obj, Meta(model=model, cached=True)
            except (ValueError, KeyError):
                path.unlink(missing_ok=True)

        if self.settings.offline:
            raise LLMUnavailable("OFFLINE=1 and this request is not in the cache")
        provider = self._provider_or_raise()

        price_in, price_out = PRICES.get(model, UNKNOWN_PRICE)
        cost_total, error = 0.0, ""
        request = list(parts)
        for _attempt in range(2):
            worst_case = MAX_TOKENS * price_out / 1e6
            if self.total_spent() + worst_case > self.settings.llm_budget_usd:
                raise LLMUnavailable(
                    f"budget guard: ${self.total_spent():.3f} spent of ${self.settings.llm_budget_usd:.2f}"
                )
            result = provider.complete(model, system, request, json_schema, EFFORT[task])
            self.calls += 1
            cost = (result.input_tokens * price_in + result.output_tokens * price_out) / 1e6
            self._record(cost)
            cost_total += cost
            if result.stop_reason == "refusal":
                raise LLMUnavailable("the model refused this request")
            if result.stop_reason == "max_tokens":
                raise LLMUnavailable("the response was cut off at max_tokens")
            try:
                obj = schema.model_validate_json(result.text)
            except ValidationError as exc:
                error = f"{exc.error_count()} validation error(s)"
                request = [*parts, Text(f"Your previous answer did not match the required schema ({error}).")]
                continue
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps({"model": model, "prompt_version": prompt_version, "response": result.text}),
                encoding="utf-8",
            )
            return obj, Meta(model=model, cached=False, cost_usd=cost_total)
        raise LLMError(f"response did not match the schema after one retry: {error}")
