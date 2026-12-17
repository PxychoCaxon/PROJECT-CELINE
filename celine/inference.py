"""Provider transport and model routing. Cognitive schemas are validated by callers."""

import asyncio
import base64
import io
import json
import os
import re
import wave
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from urllib.parse import quote, urlsplit

import aiohttp

from .model_output import MAX_ANSWER_CHARS, InvalidModelOutput


ENDPOINTS = {
    "local": "",
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "google": "https://generativelanguage.googleapis.com/v1beta",
    "openrouter": "https://openrouter.ai/api/v1",
    "openai-compatible": "",
}
ROLES = ("reading", "reflection", "embedding", "vision", "audio")
FEATURES = {
    "local": {"json", "stream", "vision", "embedding", "audio", "discovery"},
    "openai": {"json", "stream", "vision", "embedding", "audio"},
    "anthropic": {"json", "stream", "vision"},
    "google": {"json", "stream", "vision", "embedding"},
    "openrouter": {"json", "stream", "vision", "embedding"},
    "openai-compatible": {"json", "stream", "vision", "embedding", "audio"},
}
# Model-level optional capabilities must be selected explicitly on hosted routes.
DEFAULT_FEATURES = {p: (FEATURES[p] if p == "local" else {"json", "stream"}) for p in ENDPOINTS}
OPTION_FIELDS = {
    "provider", "url", "model", "capabilities", "context_tokens", "image_tokens",
    "input_usd_per_million", "output_usd_per_million", "audio_usd_per_minute",
}


def amount(value, name):
    try:
        result = Decimal(str(value))
    except (ValueError, InvalidOperation):
        raise ValueError("invalid " + name) from None
    if not result.is_finite() or not 0 <= result <= 1_000_000 or (
        result != result.quantize(Decimal("0.000001"))
    ):
        raise ValueError("invalid " + name)
    return result


def positive(value, name, default=None):
    if value is None:
        return default
    if type(value) is not int or not 1 <= value <= 10_000_000:
        raise ValueError("invalid " + name)
    return value


def endpoint(provider, value):
    try:
        url = urlsplit(value)
        valid = (url.scheme in (("http", "https") if provider == "local" else ("https",))
                 and url.hostname and url.username is None and url.password is None
                 and not url.query and not url.fragment
                 and not any(ch.isspace() or ch == "\\" for ch in value))
        _ = url.port
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("invalid inference endpoint for " + provider)
    return value.rstrip("/")


@dataclass(frozen=True)
class Route:
    provider: str
    base: str
    model: str | None
    key: str = field(default="", repr=False)
    capabilities: frozenset = frozenset()
    context: int | None = None
    image_tokens: int | None = None
    input_rate: Decimal | None = None
    output_rate: Decimal | None = None
    audio_rate: Decimal | None = None

    @property
    def paid(self):
        return self.provider != "local"

    def diagnostic(self):
        parsed = urlsplit(self.base)
        return {
            "provider": self.provider, "model": self.model,
            "host": parsed.hostname, "capabilities": sorted(self.capabilities),
            "context_tokens": self.context,
        }


def make_route(role, values, *, parent=None):
    prefix = "CELINE_" + (role.upper() if parent else "LLM")
    provider = values.get("provider", parent.provider if parent else "local")
    if not isinstance(provider, str) or provider not in ENDPOINTS:
        raise ValueError("unsupported inference provider for " + role)
    raw_base = values.get("url") or (
        parent.base if parent and parent.provider == provider else ENDPOINTS[provider]
    )
    if not isinstance(raw_base, str):
        raise ValueError("invalid inference URL for " + role)
    base = endpoint(provider, raw_base)
    same_endpoint = parent and provider == parent.provider and base == parent.base
    key = os.getenv(prefix + "_API_KEY") or (parent.key if same_endpoint else "")
    model = values.get("model")
    if model is None and role in ("primary", "reading", "reflection", "vision") and same_endpoint:
        model = parent.model
    if model is not None and (
        not isinstance(model, str) or not model or len(model) > 200
        or model == key
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in model)
        or (provider == "google" and not re.fullmatch(r"(?:models/)?[A-Za-z0-9_.-]+", model))
    ):
        raise ValueError("invalid inference model for " + role)
    if provider != "local" and (not key or not model):
        raise ValueError("an API key and explicit model are required for " + role)
    if any(not 33 <= ord(ch) <= 126 for ch in key) or (key and key in base):
        raise ValueError("invalid inference credential for " + role)

    # Capability, context and tariff metadata belong to a model, not just its host.
    same_model = same_endpoint and model == parent.model
    caps = values.get("capabilities")
    if caps is None:
        caps = sorted(parent.capabilities if same_model else DEFAULT_FEATURES[provider])
    if not isinstance(caps, list) or any(
        not isinstance(cap, str) or cap not in FEATURES[provider] for cap in caps
    ):
        raise ValueError("invalid inference capabilities for " + role)
    context = positive(values.get("context_tokens"), "context_tokens", parent.context if same_model else None)
    image = positive(values.get("image_tokens"), "image_tokens", parent.image_tokens if same_model else None)
    rates = {}
    for name in ("input", "output", "audio"):
        unit = "minute" if name == "audio" else "million"
        setting = name + "_usd_per_" + unit
        rates[name] = amount(values[setting], setting) if setting in values else (
            getattr(parent, name + "_rate") if same_model else None
        )
    if provider != "local":
        if role == "audio" and "audio" in caps:
            if not rates["audio"]:
                raise ValueError("a paid audio route requires a positive duration rate")
        elif not context or not rates["input"] or (
            role != "embedding" and not rates["output"]
        ):
            raise ValueError("paid routes require context and positive applicable token rates: " + role)
        if "vision" in caps and not image:
            raise ValueError("paid vision requires a conservative image_tokens allowance")
    return Route(provider, base, model, key, frozenset(caps), context, image, *rates.values())


def from_env():
    try:
        options = json.loads(os.getenv("CELINE_INFERENCE_ROUTES") or "{}", parse_float=Decimal)
    except (ValueError, RecursionError):
        raise ValueError("invalid CELINE_INFERENCE_ROUTES") from None
    if not isinstance(options, dict) or any(
        role not in ("primary", *ROLES)
        or not isinstance(values, dict)
        or set(values) - OPTION_FIELDS
        for role, values in options.items()
    ):
        raise ValueError("invalid inference route fields")
    primary_options = {
        "provider": os.getenv("CELINE_LLM_PROVIDER") or "local",
        "url": os.getenv("CELINE_LLM_URL") or None,
        "model": os.getenv("CELINE_MODEL") or None,
        **options.get("primary", {}),
    }
    primary = make_route("primary", primary_options)
    routes = {}
    for role in ROLES:
        model = os.getenv("CELINE_" + role.upper() + "_MODEL")
        url = os.getenv("CELINE_VISION_URL") if role == "vision" else None
        if not (role in options or model or url):
            continue
        legacy = {"model": model}
        if url:
            legacy.update(url=url)
            if primary.paid and "provider" not in options.get(role, {}):
                raise ValueError("a separate vision URL requires an explicit provider")
        routes[role] = make_route(role, {**legacy, **options.get(role, {})}, parent=primary)
    return primary, routes


class UnsupportedInference(RuntimeError):
    pass


class ProviderError(aiohttp.ClientError):
    def __init__(self, status, retry_after=None):
        self.status, self.retry_after = status, retry_after
        super().__init__(f"inference provider HTTP {status}")


@dataclass(frozen=True)
class Usage:
    input: int | None
    output: int | None
    cached: int = 0
    cache_write: int = 0
    reasoning: int = 0


def tokens(value):
    return value if type(value) is int and 0 <= value <= 2_000_000_000 else None


def normalize_usage(p, raw):
    raw = raw if isinstance(raw, dict) else {}
    if p == "anthropic":
        cached = tokens(raw.get("cache_read_input_tokens")) or 0
        writes = tokens(raw.get("cache_creation_input_tokens")) or 0
        inp = tokens(raw.get("input_tokens"))
        return Usage(None if inp is None else inp + cached + writes,
                     tokens(raw.get("output_tokens")), cached, writes)
    if p == "google":
        reasoning = tokens(raw.get("thoughtsTokenCount")) or 0
        output = tokens(raw.get("candidatesTokenCount"))
        return Usage(tokens(raw.get("promptTokenCount")),
                     None if output is None else output + reasoning,
                     tokens(raw.get("cachedContentTokenCount")) or 0, reasoning=reasoning)
    inp = raw.get("prompt_tokens_details")
    out = raw.get("completion_tokens_details")
    return Usage(tokens(raw.get("prompt_tokens")), tokens(raw.get("completion_tokens")),
                 (tokens(inp.get("cached_tokens")) or 0) if isinstance(inp, dict) else 0,
                 reasoning=(tokens(out.get("reasoning_tokens")) or 0) if isinstance(out, dict) else 0)


@dataclass(frozen=True)
class Estimate:
    input: int = 0
    output: int = 0
    minutes: Decimal = Decimal(0)


@dataclass
class Result:
    content: object
    usage: Usage
    model: str | None = None


def textual_bound(messages, route, output):
    size = 128 + 32 * len(messages)
    for row in messages:
        contents = row["content"]
        if isinstance(contents, str):
            size += len(contents.encode("utf-8"))
        else:
            for part in contents:
                if part["type"] == "text":
                    size += len(part["text"].encode("utf-8")) + 16
                else:
                    size += (route.image_tokens or 0) + 32
    if route.context is not None and size + output > route.context:
        raise InvalidModelOutput("request exceeds the configured model context")
    return Estimate(size, output)


def audio_estimate(wav):
    try:
        with wave.open(io.BytesIO(wav), "rb") as source:
            frames = source.getnframes()
            if len(source.readframes(frames)) != frames * source.getsampwidth() * source.getnchannels():
                raise ValueError("invalid WAV length")
            seconds = (frames + source.getframerate() - 1) // source.getframerate()
    except (EOFError, wave.Error, ZeroDivisionError):
        raise ValueError("invalid WAV audio") from None
    if seconds < 1 or seconds > 1800:
        raise ValueError("invalid WAV duration")
    # Round up to the next billable second, then conservatively round decimal minutes.
    return Estimate(minutes=Decimal(seconds) / 60)


def content_parts(content, provider):
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    parts = []
    for part in content:
        if part["type"] == "text":
            parts.append({"type": "text", "text": part["text"]} if provider == "anthropic"
                         else {"text": part["text"]})
        else:
            data = part["image_url"]["url"].removeprefix("data:image/jpeg;base64,")
            image = {"media_type": "image/jpeg", "data": data}
            if provider == "anthropic":
                parts.append({"type": "image", "source": {"type": "base64", **image}})
            else:
                parts.append({"inlineData": {"mimeType": image["media_type"], "data": data}})
    return parts


def request_body(route, payload, output, streaming):
    p = route.provider
    model = route.model
    if p not in ("anthropic", "google"):
        body = {"model": model, **payload}
        body["max_completion_tokens" if p == "openai" else "max_tokens"] = output
        if streaming:
            body["stream"] = True
            if p in ("openai", "openrouter"):
                body["stream_options"] = {"include_usage": True}
        if p == "openrouter":
            body["provider"] = {"allow_fallbacks": False, "require_parameters": True}
        if p == "openai":
            # Several reasoning models reject a caller-supplied temperature.
            body.pop("temperature", None)
        return "/chat/completions", body
    system = "\n\n".join(x["content"] for x in payload["messages"] if x["role"] == "system")
    messages = [x for x in payload["messages"] if x["role"] != "system"]
    if p == "anthropic":
        body = {
            "model": model, "max_tokens": output,
            "messages": [dict(role=x["role"], content=content_parts(x["content"], p)) for x in messages],
        }
        if system:
            body["system"] = system
        if payload.get("response_format"):
            # CELINE accepts a variety of closed schemas, validated after transport.
            body["system"] = system + "\n\nReturn only one JSON object."
        if streaming:
            body["stream"] = True
        return "/messages", body
    cfg = {"maxOutputTokens": output}
    if payload.get("response_format"):
        cfg["responseMimeType"] = "application/json"
    body = {
        "contents": [dict(role="model" if x["role"] == "assistant" else x["role"],
                          parts=content_parts(x["content"], p)) for x in messages],
        "generationConfig": cfg,
    }
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    action = "streamGenerateContent?alt=sse" if streaming else "generateContent"
    return "/models/" + quote(model.removeprefix("models/"), safe="") + ":" + action, body


def normalized(p, data):
    if not isinstance(data, dict) or data.get("error"):
        raise InvalidModelOutput("invalid provider response")
    if p == "anthropic":
        if data.get("stop_reason") not in (None, "end_turn", "stop_sequence"):
            raise InvalidModelOutput("provider stopped without a complete answer")
        return Result(data.get("content"), normalize_usage(p, data.get("usage")), data.get("model"))
    if p == "google":
        candidates = data.get("candidates") or [{}]
        candidate = candidates[0]
        if candidate.get("finishReason") not in (None, "STOP"):
            raise InvalidModelOutput("provider stopped without a complete answer")
        parts = candidate.get("content", {}).get("parts", [])
        return Result("".join(x.get("text", "") for x in parts if not x.get("thought")),
                      normalize_usage(p, data.get("usageMetadata")), data.get("modelVersion"))
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    if choice.get("finish_reason") not in (None, "stop") or message.get("refusal"):
        raise InvalidModelOutput("provider stopped without a complete answer")
    return Result(message.get("content"), normalize_usage(p, data.get("usage")), data.get("model"))


async def events(lines):
    fields = []
    size = 0
    async for line in lines:
        if line.startswith(b"data:"):
            fragment = line[5:].strip()
            fields.append(fragment)
            size += len(fragment) + 1
            if size > 2_000_000:
                raise InvalidModelOutput("provider event exceeds response budget")
        elif not line.strip() and fields:
            yield b"\n".join(fields)
            fields.clear()
            size = 0
    if fields:
        yield b"\n".join(fields)


async def collect_native(lines, provider):
    content = []
    usage = {}
    model = None
    finished = False
    size = 0
    async for raw in events(lines):
        item = json.loads(raw)
        kind = item.get("type")
        if item.get("error") or kind == "error":
            raise InvalidModelOutput("provider stream error")
        if provider == "anthropic":
            if kind == "message_start":
                model = item["message"].get("model")
                usage.update(item["message"].get("usage") or {})
            if kind == "message_delta":
                stop = item.get("delta", {}).get("stop_reason")
                if stop not in (None, "end_turn", "stop_sequence"):
                    raise InvalidModelOutput("provider stopped without a complete answer")
                usage.update(item.get("usage") or {})
            block = item.get("delta", {})
            fragment = block.get("text", "") if kind == "content_block_delta" else ""
            finished = finished or kind == "message_stop"
        else:
            result = normalized(provider, item)
            candidate = (item.get("candidates") or [{}])[0]
            finished = finished or candidate.get("finishReason") == "STOP"
            usage.update(item.get("usageMetadata") or {})
            fragment = result.content
            model = result.model or model
        size += len(fragment)
        if size > MAX_ANSWER_CHARS:
            raise InvalidModelOutput("provider stream exceeds response budget")
        if fragment:
            content.append(fragment)
    if not finished or not content:
        raise InvalidModelOutput("incomplete provider stream")
    return Result("".join(content), normalize_usage(provider, usage), model)


class Transport:
    def __init__(self, http, timeout):
        self.http, self.timeout = http, timeout

    async def request(self, route, path, *, payload=None, form=None, stream=None):
        headers = {}
        if route.key:
            if route.provider == "anthropic":
                headers.update({"x-api-key": route.key, "anthropic-version": "2023-06-01"})
            elif route.provider == "google":
                headers["x-goog-api-key"] = route.key
            else:
                headers["Authorization"] = "Bearer " + route.key
        verb = self.http.get if payload is None and form is None else self.http.post
        options = {"json": payload} if payload is not None else {"data": form} if form is not None else {}
        try:
            async with verb(route.base + path, **options, headers=headers,
                            timeout=self.timeout, allow_redirects=False) as response:
                if not 200 <= response.status < 300:
                    raise ProviderError(response.status, response.headers.get("Retry-After"))
                if stream and response.content_type == "text/event-stream":
                    return await stream(response.content)
                parts = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    parts.extend(chunk)
                    if len(parts) > 2_000_000:
                        raise InvalidModelOutput("provider response exceeds response budget")
                return json.loads(parts)
        except (ProviderError, InvalidModelOutput, asyncio.CancelledError, TimeoutError):
            raise
        except aiohttp.ClientError:
            raise aiohttp.ClientError("inference transport unavailable") from None
        except (KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError):
            raise InvalidModelOutput("invalid provider response") from None

    async def complete(self, route, payload, output, streaming, collect_openai):
        path, body = request_body(route, payload, output, streaming)
        async def collect(lines):
            if route.provider in ("anthropic", "google"):
                return await collect_native(lines, route.provider)
            return await collect_openai(lines)

        data = await self.request(route, path, payload=body, stream=collect if streaming else None)
        try:
            return data if isinstance(data, Result) else normalized(route.provider, data)
        except (AttributeError, TypeError, IndexError, KeyError):
            raise InvalidModelOutput("invalid provider response") from None

    async def embed(self, route, text):
        if route.provider == "google":
            model = route.model.removeprefix("models/")
            data = await self.request(route, "/models/" + quote(model, safe="") + ":embedContent",
                                      payload={"model": "models/" + model,
                                               "content": {"parts": [{"text": text}]}})
            if "embedding" not in data:
                raise InvalidModelOutput("embedding unavailable")
            return Result(data["embedding"].get("values"), normalize_usage("google", data.get("usageMetadata")))
        data = await self.request(route, "/embeddings", payload={"model": route.model, "input": text})
        return Result(data["data"][0]["embedding"], normalize_usage(route.provider, data.get("usage")))

    async def transcribe(self, route, wav):
        form = aiohttp.FormData()
        form.add_field("model", route.model)
        form.add_field("file", wav, filename="authorized.wav", content_type="audio/wav")
        data = await self.request(route, "/audio/transcriptions", form=form)
        return Result(data["text"], normalize_usage(route.provider, data.get("usage")))

    async def models(self, route):
        data = await self.request(route, "/models")
        key = "models" if route.provider == "google" else "data"
        ident = "name" if route.provider == "google" else "id"
        return [x[ident].removeprefix("models/") for x in data[key] if isinstance(x.get(ident), str)]


def jpeg_message(instruction, context, pixels):
    image = "data:image/jpeg;base64," + base64.b64encode(pixels).decode("ascii")
    return [
        {"role": "system", "content": instruction},
        {"role": "user", "content": [
            {"type": "text", "text": context[:1600]},
            {"type": "image_url", "image_url": {"url": image}},
        ]},
    ]
