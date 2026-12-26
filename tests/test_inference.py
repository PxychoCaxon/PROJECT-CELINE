import asyncio
import io
import json
import os
import tempfile
import unittest
import uuid
import wave
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import aiohttp
from aiohttp import web

from celine import inference, inference_budget
from celine.db import migrate, open_pool
from celine.language import Character, Language, ModelBudgetExceeded
from celine.model_output import InvalidModelOutput
from celine.world import World


class ProviderContracts(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.reply = None
        app = web.Application()
        app.router.add_route("*", "/{path:.*}", self.endpoint)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.url = f"http://127.0.0.1:{self.runner.addresses[0][1]}"
        self.http = aiohttp.ClientSession()
        self.transport = inference.Transport(self.http, aiohttp.ClientTimeout(total=1))

    async def asyncTearDown(self):
        await self.http.close()
        await self.runner.cleanup()

    async def endpoint(self, req):
        if req.content_type.startswith("multipart/"):
            parts = await req.post()
            body = {"model": parts["model"], "file": parts["file"].file.read()}
        else:
            body = await req.json() if req.can_read_body else None
        self.requests.append((req.method, req.path_qs, dict(req.headers), body))
        if isinstance(self.reply, web.Response):
            return self.reply
        if isinstance(self.reply, bytes):
            return web.Response(body=self.reply, content_type="text/event-stream")
        return web.json_response(self.reply)

    def route(self, provider, model="example"):
        # Test-only loopback routes exercise wire requests without external calls.
        return inference.Route(
            provider, self.url, model, "" if provider == "local" else "fixture-key",
            frozenset(inference.FEATURES[provider]),
        )

    async def ask(self, provider, *, stream=False, structured=False, image=False):
        messages = (inference.jpeg_message("second", "source", b"jpeg") if image
                    else [{"role": "system", "content": "second"}, {"role": "user", "content": "source"}])
        payload = {"messages": [{"role": "system", "content": "first"}, *messages], "temperature": 0}
        if structured:
            payload["response_format"] = {"type": "json_object"}
        return await self.transport.complete(self.route(provider), payload, 200, stream, Language.collect_wording)

    async def test_openai_family(self):
        self.reply = {"model": "sample", "choices": [{"message": {"content": '{"result":1}'},
                      "finish_reason": "stop"}], "usage": {"prompt_tokens": 150, "completion_tokens": 12,
                      "prompt_tokens_details": {"cached_tokens": 10},
                      "completion_tokens_details": {"reasoning_tokens": 5}}}
        for provider in ("local", "openai", "openrouter", "openai-compatible"):
            with self.subTest(provider=provider):
                result = await self.ask(provider, structured=True, image=provider == "openai")
                method, path, headers, body = self.requests[-1]
                self.assertEqual((method, path), ("POST", "/chat/completions"))
                self.assertEqual(headers.get("Authorization"),
                                 None if provider == "local" else "Bearer fixture-key")
                self.assertEqual(body["response_format"], {"type": "json_object"})
                self.assertEqual(body["max_completion_tokens" if provider == "openai" else "max_tokens"], 200)
                if provider == "openai":
                    self.assertNotIn("temperature", body)
                    self.assertEqual(body["messages"][-1]["content"][1]["image_url"]["url"],
                                     "data:image/jpeg;base64,anBlZw==")
                if provider == "openrouter":
                    self.assertFalse(body["provider"]["allow_fallbacks"])
                self.assertEqual(json.loads(result.content), {"result": 1})
                self.assertEqual(result.usage, inference.Usage(150, 12, 10, reasoning=5))

    async def test_anthropic_vision(self):
        self.reply = {"model": "example", "stop_reason": "end_turn", "content": [
            {"type": "thinking", "thinking": "private"}, {"type": "text", "text": "{}"}
        ], "usage": {"input_tokens": 100, "output_tokens": 7,
                     "cache_read_input_tokens": 20, "cache_creation_input_tokens": 30}}
        result = await self.ask("anthropic", structured=True, image=True)
        _, path, headers, body = self.requests[-1]
        self.assertEqual(path, "/messages")
        self.assertEqual(headers["x-api-key"], "fixture-key")
        self.assertEqual(headers["anthropic-version"], "2023-06-01")
        self.assertTrue(body["system"].startswith("first\n\nsecond"))
        self.assertNotIn("response_format", body)
        self.assertEqual(body["messages"][0]["content"][1]["source"]["data"], "anBlZw==")
        self.assertEqual(result.usage, inference.Usage(150, 7, 20, 30))
        self.assertEqual(json.loads(result.content[-1]["text"]), {})

    async def test_google_vision_and_usage(self):
        self.reply = {"modelVersion": "example", "candidates": [{"finishReason": "STOP",
                      "content": {"parts": [{"thought": True, "text": "private"}, {"text": "{}"}]}}],
                      "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 8,
                                        "thoughtsTokenCount": 36, "cachedContentTokenCount": 10}}
        result = await self.ask("google", structured=True, image=True)
        _, path, headers, body = self.requests[-1]
        self.assertEqual(path, "/models/example:generateContent")
        self.assertEqual(headers["x-goog-api-key"], "fixture-key")
        self.assertEqual(body["systemInstruction"]["parts"][0]["text"], "first\n\nsecond")
        self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(body["contents"][0]["parts"][1]["inlineData"]["mimeType"], "image/jpeg")
        self.assertEqual(result.content, "{}")
        self.assertEqual(result.usage, inference.Usage(120, 44, 10, reasoning=36))

    async def test_provider_streams_and_disconnect(self):
        def sse(*items):
            return "".join("data: " + json.dumps(x) + "\n\n" for x in items).encode()
        self.reply = sse(
            {"type": "message_start", "message": {"model": "example", "usage": {"input_tokens": 100}}},
            {"type": "content_block_delta", "delta": {"text": "YES"}},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 3}},
            {"type": "message_stop"},
        )
        result = await self.ask("anthropic", stream=True)
        self.assertEqual((result.content, result.usage.output), ("YES", 3))
        self.reply = sse(
            {"candidates": [{"content": {"parts": [{"text": "YES"}]}}]},
            {"candidates": [{"finishReason": "STOP"}],
             "usageMetadata": {"promptTokenCount": 65, "candidatesTokenCount": 2}},
        )
        result = await self.ask("google", stream=True)
        self.assertEqual(result.content, "YES")
        self.assertEqual(self.requests[-1][1], "/models/example:streamGenerateContent?alt=sse")
        self.reply = sse(
            {"choices": [{"delta": {"content": "YES"}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 1}},
        ) + b"data: [DONE]\n\n"
        result = await self.ask("openai", stream=True)
        self.assertEqual((result.content, result.usage.output), ("YES", 1))
        self.assertEqual(self.requests[-1][3]["stream_options"], {"include_usage": True})
        self.reply = sse({"candidates": [{"content": {"parts": [{"text": "partial"}]}}]})
        with self.assertRaises(InvalidModelOutput):
            await self.ask("google", stream=True)

    async def test_embedding_and_audio(self):
        self.reply = {"embedding": {"values": [1, 2, 3]}}
        result = await self.transport.embed(self.route("google"), "evidence")
        self.assertEqual(result.content, [1, 2, 3])
        self.assertIsNone(result.usage.input)
        self.assertEqual(self.requests[-1][1], "/models/example:embedContent")
        self.reply = {"data": [{"embedding": [1, 2]}], "usage": {"prompt_tokens": 12}}
        result = await self.transport.embed(self.route("openai"), "evidence")
        self.assertEqual((result.content, result.usage.input), ([1, 2], 12))
        self.reply = {"text": "speech"}
        buf = io.BytesIO()
        with wave.open(buf, "wb") as handle:
            handle.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            handle.writeframes(b"\x00\x00" * 8000)
        audio = buf.getvalue()
        result = await self.transport.transcribe(self.route("openai"), audio)
        self.assertEqual(result.content, "speech")
        self.assertEqual(self.requests[-1][3], {"model": "example", "file": audio})
        self.assertEqual(inference.audio_estimate(audio).minutes, Decimal(1) / 60)

    async def test_errors_never_follow_redirects_or_echo_payloads(self):
        for status in (301, 400, 401, 402, 404, 429, 500):
            self.reply = web.Response(status=status, headers={"Location": self.url + "/wrong",
                                      "Retry-After": "9"}, text="fixture-key and prompt")
            total = len(self.requests)
            with self.assertRaises(inference.ProviderError) as error:
                await self.ask("openai")
            self.assertEqual(error.exception.status, status)
            self.assertEqual(error.exception.retry_after, "9")
            self.assertNotIn("fixture-key", str(error.exception))
            self.assertEqual(len(self.requests), total + 1)
        self.reply = {"choices": [{"finish_reason": "length", "message": {"content": "YES"}}]}
        with self.assertRaises(InvalidModelOutput):
            await self.ask("openai")

    async def test_context_and_unsupported_capabilities_do_not_dispatch(self):
        gateway = Language(self.http, self.url, "example", Character(), World(), 1)
        gateway.primary = replace(self.route("anthropic"), context=10)
        with self.assertRaises(InvalidModelOutput):
            await gateway.ask("Use evidence", {"evidence": "retain this commitment"})
        self.assertIsNone(await gateway.embed("no embedding configured"))
        with self.assertRaises(ValueError):
            await gateway.transcribe(b"wav")
        self.assertEqual(self.requests, [])

    async def test_cooldown_does_not_redispatch(self):
        gateway = Language(self.http, self.url, "example", Character(), World(), 1)

        @asynccontextmanager
        async def meter(*args):
            yield {}

        gateway.meter = meter
        gateway.primary = self.route("openai")
        self.reply = web.Response(status=429, headers={"Retry-After": "10"})
        with self.assertRaises(inference.ProviderError):
            await gateway.ask("Return JSON", {})
        with self.assertRaises(inference.UnsupportedInference):
            await gateway.ask("Return JSON", {})
        self.assertEqual(len(self.requests), 1)


class RouteConfiguration(unittest.TestCase):
    def test_mixed_routes_and_credential_scoping(self):
        with patch.dict(os.environ, {
            "CELINE_LLM_PROVIDER": "openai", "CELINE_MODEL": "dialogue",
            "CELINE_LLM_API_KEY": "only-openai",
            "CELINE_READING_API_KEY": "only-claude",
            "CELINE_INFERENCE_ROUTES": json.dumps({
                "primary": {"context_tokens": 128000, "input_usd_per_million": 1, "output_usd_per_million": 5},
                "reading": {"provider": "anthropic", "model": "reader", "context_tokens": 200000,
                            "input_usd_per_million": 1, "output_usd_per_million": 5},
                "embedding": {"provider": "local", "url": "http://host:9000/v1", "model": "embed"},
            }),
        }, clear=True):
            primary, routes = inference.from_env()
            self.assertEqual(primary.key, "only-openai")
            self.assertEqual(routes["reading"].key, "only-claude")
            self.assertEqual(routes["embedding"].key, "")
            self.assertNotIn("only-claude", repr(routes))
            del os.environ["CELINE_READING_API_KEY"]
            with self.assertRaisesRegex(ValueError, "API key"):
                inference.from_env()

    def test_custom_host_and_budget_required(self):
        with patch.dict(os.environ, {"CELINE_LLM_URL": "http://local:1234/v1"}, clear=True):
            primary, _ = inference.from_env()
            self.assertFalse(primary.paid)
            self.assertIsNone(primary.model)
        with patch.dict(os.environ, {
            "CELINE_LLM_PROVIDER": "openai-compatible", "CELINE_LLM_URL": "http://remote/v1"
        }, clear=True):
            with self.assertRaisesRegex(ValueError, "endpoint"):
                inference.from_env()
            with self.assertRaises(ValueError):
                inference_budget.Budget.from_env(True)


@unittest.skipUnless(os.getenv("CELINE_TEST_URL"), "requires isolated PostgreSQL")
class LedgerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.inner = await open_pool(os.environ["CELINE_TEST_URL"])
        self.addAsyncCleanup(self.inner.close)
        self.schema = "inference_" + uuid.uuid4().hex
        self.assertEqual(await self.inner.fetchval("SELECT current_database()"), "celine_test")
        await self.inner.execute("CREATE SCHEMA " + self.schema)
        self.addAsyncCleanup(self.inner.execute, "DROP SCHEMA " + self.schema + " CASCADE")
        await migrate(self, Path("migrations"))
        self.route = inference.Route("openai", "https://api.openai.com/v1", "fixture",
                                     input_rate=Decimal(1), output_rate=Decimal(4))
        self.date = datetime(2026, 11, 1, 12, tzinfo=UTC)
        self.policy = inference_budget.Budget(Decimal(".0021"), Decimal(".0035"), 10, 10000, 10000,
                                               3, Decimal(".25"))
        self.request = inference.Estimate(1100, 200)

    @asynccontextmanager
    async def acquire(self):
        async with self.inner.acquire() as connection:
            await connection.execute("SET search_path TO " + self.schema)
            yield connection

    async def reserve(self, task="wording", at=None):
        async with self.acquire() as c, c.transaction():
            await c.execute("SELECT pg_advisory_xact_lock(797010)")
            return await inference_budget.reserve(c, self.route, task, self.request,
                                                  self.policy, at or self.date, 10)

    async def test_atomic_reservation_and_restart(self):
        outcomes = await asyncio.gather(*(self.reserve() for _ in range(8)), return_exceptions=True)
        admitted = [x for x in outcomes if type(x) is int]
        self.assertEqual(len(admitted), 1)
        self.assertTrue(all(type(x) is int or isinstance(x, ModelBudgetExceeded) for x in outcomes))
        with self.assertRaises(ModelBudgetExceeded):
            await self.reserve()
        # Expiring a worker lease frees concurrency, but keeps the possible charge.
        async with self.acquire() as c:
            await c.execute("UPDATE inference_attempt SET lease_until=now()-interval '1 second'")
        with self.assertRaises(ModelBudgetExceeded):
            await self.reserve()
        async with self.acquire() as c:
            await inference_budget.settle(c, admitted[0], self.route, self.request,
                                           {"prompt_tokens": 100, "completion_tokens": 20}, False, 25)
            await inference_budget.settle(c, admitted[0], self.route, self.request, {}, True, 25)
            self.assertEqual(await c.fetchval("SELECT estimate_usd FROM inference_attempt"), Decimal(".00018"))
        self.assertIsInstance(await self.reserve(), int)

    async def test_unknown_usage_and_utc_rollover(self):
        first = await self.reserve()
        async with self.acquire() as c:
            await inference_budget.settle(c, first, self.route, self.request, {}, True, 20)
            self.assertEqual(await c.fetchval("SELECT state FROM inference_attempt"), "uncertain")
        with self.assertRaises(ModelBudgetExceeded):
            await self.reserve(at=self.date + timedelta(days=1))
        self.assertIsInstance(await self.reserve(at=self.date + timedelta(days=30)), int)

    async def test_foreground_reservation(self):
        with self.assertRaises(ModelBudgetExceeded):
            await self.reserve("reading")
        self.assertIsInstance(await self.reserve("wording"), int)

    async def test_existing_schema_migration_preserves_ledger(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            for migration in sorted(Path("migrations").glob("*.sql")):
                if migration.name >= "015_":
                    break
                (root / migration.name).write_bytes(migration.read_bytes())
            # Rebuild a disposable schema as it would exist before this release.
            async with self.inner.acquire() as c:
                await c.execute("DROP SCHEMA " + self.schema + " CASCADE")
                await c.execute("CREATE SCHEMA " + self.schema)
            await migrate(self, root)
            async with self.acquire() as c:
                await c.execute("INSERT INTO daily_usage(day,task,calls) VALUES($1,'wording',9)", self.date.date())
            await migrate(self)
            await migrate(self)
            async with self.acquire() as c:
                self.assertEqual(await c.fetchval("SELECT calls FROM daily_usage"), 9)
                self.assertEqual(await c.fetchval("SELECT count(*) FROM inference_attempt"), 0)
                self.assertEqual(await c.fetchval("SELECT count(*) FROM celine_migration"),
                                 len(list(Path("migrations").glob("*.sql"))))

    async def test_mixed_dispatch_and_dst_metering(self):
        seen = []

        async def handle(req):
            body = await req.json()
            seen.append((req.path, req.headers.get("Authorization"), req.headers.get("x-api-key"), body["model"]))
            if req.path == "/messages":
                return web.json_response({
                    "content": [{"type": "text", "text": '{"finding":"observed"}'}],
                    "stop_reason": "end_turn", "usage": {"input_tokens": 100, "output_tokens": 10},
                })
            return web.json_response({
                "choices": [{"message": {"content": "YES"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 1},
            })

        app = web.Application()
        app.router.add_post("/chat/completions", handle)
        app.router.add_post("/messages", handle)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        base = f"http://127.0.0.1:{runner.addresses[0][1]}"
        async with aiohttp.ClientSession() as session:
            world = World(dict(World().cfg, zone="America/New_York"))
            gateway = Language(session, base, "chat", Character(), world, 5)
            gateway.pool = self
            gateway.policy = self.policy
            gateway.primary = replace(self.route, base=base, model="chat", key="chat-only",
                                      input_rate=Decimal(".01"), output_rate=Decimal(".01"))
            gateway.routes["reading"] = replace(gateway.primary, provider="anthropic", model="reader",
                                                key="reader-only")
            gateway.clock = lambda: datetime(2026, 11, 1, 5, 59, tzinfo=UTC)
            self.assertEqual(await gateway.ask("Return a verdict", {}, verdict=True), {"valid": True})
            gateway.clock = lambda: datetime(2026, 11, 1, 6, 1, tzinfo=UTC)
            self.assertEqual(await gateway.ask("Summarize in a JSON object", {}, task="reading"),
                             {"finding": "observed"})
            self.assertEqual(seen, [
                ("/chat/completions", "Bearer chat-only", None, "chat"),
                ("/messages", None, "reader-only", "reader"),
            ])
            async with self.acquire() as c:
                self.assertEqual(await c.fetchval("SELECT count(DISTINCT day) FROM daily_usage"), 1)
                self.assertEqual(await c.fetchval("SELECT count(*) FROM inference_attempt WHERE state='settled'"), 2)
                self.assertEqual(await c.fetchval("SELECT sum(input_tokens) FROM inference_attempt"), 110)
            gateway.policy = replace(self.policy, daily_calls=2)
            with self.assertRaises(ModelBudgetExceeded):
                await gateway.ask("Return a verdict", {}, verdict=True)
            self.assertEqual(len(seen), 2)
