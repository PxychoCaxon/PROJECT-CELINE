import json
import unittest
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import aiohttp
from aiohttp import web

from celine.bridge import Bridge
from celine.engine import Engine
from celine.language import Character, InvalidModelOutput, Language
from celine.model_output import model_object
from celine.vision import FIELDS, Vision
from celine.world import World


class Protocol(unittest.IsolatedAsyncioTestCase):
    async def test_rejected_visual_and_bad_appraisal_keep_ordinary_wording(self):
        self.language.model = "koboldcpp/fixture"
        context = {"history": [], "cognitive_version": 1, "visual_artifacts": [
            {"artifact": "a" * 32, "version": 1}]}
        latest = "how was your morning?"
        self.replies.extend([
            json.dumps({"action": "none", "visual": {"action": "show", "evidence": latest}}),
            "NO", '{"action":"none","cognition":{"memory_ids":[999]}}',
            "pretty quiet.", "YES",
        ])
        action, facts = await self.language.interpret(context, {"body": latest, "at": datetime.now(UTC)})
        self.assertTrue(action["unplanned"])
        self.assertEqual(facts, [])
        self.assertNotIn("visual", action)
        ordinary = self.requests[2]["grammar"].splitlines()[1]
        self.assertNotIn("visual", ordinary)
        self.assertNotIn("cognition?", ordinary)
        self.assertEqual(await self.language.render({**context, "latest": latest}, "reply"), "pretty quiet.")

    async def test_kobold_voice_recovery_requires_confirmation(self):
        self.language.model = "koboldcpp/fixture"
        context = {"history": [], "cognitive_version": 1, "voice_capability": "configured Discord voice"}
        for latest, verdict in [("could you join vc?", "YES"), ("don't join vc", "NO")]:
            self.replies.extend(['{"action":"none","facts":[]}', verdict])
            action, _ = await self.language.interpret(context, {"body": latest, "at": datetime.now(UTC)})
            self.assertIn("voice", self.requests[-2]["grammar"].splitlines()[1])
            self.assertEqual(action.get("voice_request"), "join" if verdict == "YES" else None)
        self.replies.append("i joined the voice channel.")
        with self.assertRaisesRegex(InvalidModelOutput, "unverified"):
            await self.language.render(context, "reply")

    async def test_source_and_caption_claim_validation(self):
        context = {"discovery": {"url": "https://example.org/actual"},
                   "observations": [{"type": "discovery", "coverage": "transcript"}]}
        self.replies.extend(["i watched it.", "see https://example.org/other", "YES",
                             "the transcript raised a question.", "YES"])
        for _ in range(2):
            with self.assertRaises(InvalidModelOutput):
                await self.language.render(context, "discovery")
        self.assertEqual(await self.language.render(context, "discovery"),
                         "the transcript raised a question. https://example.org/actual")

    async def test_empty_and_malformed_provider_results_fail_closed(self):
        for answer in ("", "{}", '{"action":"none","facts":[null]}'):
            self.replies.append(answer)
            if "facts" in answer:
                self.assertEqual(await self.language.interpret({"history":[]}, {"body":"hi","at":datetime.now(UTC)}),
                                 ({"action":"none"}, []))
            else:
                with self.assertRaises(InvalidModelOutput):
                    await self.language.interpret({"history":[]}, {"body":"hi","at":datetime.now(UTC)})

    async def asyncSetUp(self):
        self.replies = []
        self.requests = []

        async def models(req):
            return web.json_response({"data": [{"id": "fixture"}]})

        async def completion(req):
            payload = await req.json()
            self.requests.append(payload)
            return web.json_response({"choices": [{"message": {"content": self.replies.pop(0)}}]})

        app = web.Application()
        app.add_routes(
            [web.get("/v1/models", models), web.post("/v1/chat/completions", completion)]
        )
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", 0).start()
        self.http = aiohttp.ClientSession()
        self.world = World()
        self.language = Language(
            self.http,
            f"http://127.0.0.1:{self.runner.addresses[0][1]}/v1",
            None,
            Character(),
            self.world,
            timeout_seconds=3,
        )

    async def asyncTearDown(self):
        await self.http.close()
        await self.runner.cleanup()

    async def test_restricted_context_preserves_selected_intention_and_source(self):
        self.world.cfg["context_characters"] = 1200
        intent = {"kind": "SHARE_DISCOVERY", "motivation": "Ask about the comparison."}
        discovery = {"url": "https://example.org/source", "checkpoint": {"coverage": "metadata only"}}
        given = {
            "selected_intention": intent, "discovery": discovery,
            "subjective_state": {"attention": {"text": "The comparison raised a question."}},
            "history": [{"body": "old detail " * 60}] * 10,
            "world_history": [["read", "previous", "complete"]] * 40,
            "pending_intentions": [intent] * 8,
        }
        dialogue = json.loads(self.language.pack(given))
        self.assertEqual(dialogue["subjective_state"], given["subjective_state"])
        for packed in (dialogue, json.loads(self.language.pack({**given, "draft": "draft"}, purpose="validation"))):
            self.assertEqual(packed["selected_intention"], intent)
            self.assertEqual(packed["discovery"], discovery)

    async def test_model_discovery_and_time_grounding(self):
        latest = "let's meet tomorrow at eight"
        self.replies.append(
            json.dumps(
                {
                    "action": "book",
                    "evidence": latest,
                    "kind": "conversation",
                    "time": "tomorrow 20:00",
                    "minutes": 30,
                    "facts": [],
                }
            )
        )
        result, _ = await self.language.interpret(
            {"history": []}, {"body": latest, "at": datetime.now(UTC)}
        )
        self.assertIsNone(self.world.resolve(result["time"], datetime.now(UTC)))
        self.assertEqual(self.requests[0]["model"], "fixture")

    async def test_voice_guard_and_malformed_output(self):
        self.replies.extend(['{"text":"the org. had notes for me."}', '{"valid":true}'])
        self.assertEqual(
            await self.language.render({"current": "review"}, "reply"), "the org. had notes for me."
        )
        self.assertIn("Core Identity", self.requests[0]["messages"][0]["content"])
        self.replies.extend(['{"text":"i was out in town."}', '{"valid":false}'])
        with self.assertRaises(InvalidModelOutput):
            await self.language.render({}, "reply")
        self.replies.append("invalid json")
        with self.assertRaises(ValueError):
            await self.language.interpret(
                {"history": []}, {"body": "my plans changed", "at": datetime.now(UTC)}
            )

    async def test_interpretation_and_wording_are_separate(self):
        self.replies.extend(
            [
                '{"action":"none","facts":[]}',
                "halfway through a chapter.",
                "<think>checked</think>YES",
            ]
        )
        action, _ = await self.language.interpret(
            {"history": []}, {"body": "what are you reading?", "at": datetime.now(UTC)}
        )
        result = await self.language.render({"selected_action": action}, "reply")
        self.assertNotIn("draft", action)
        self.assertEqual(result, "halfway through a chapter.")
        self.assertEqual(
            [r["temperature"] for r in self.requests], [0, self.world.cfg["temperature"], 0]
        )
        self.assertEqual(len(self.requests), 3)
        self.replies.extend(["just reading.", "yes"])
        self.assertEqual(await self.language.render({}, "reply"), "just reading.")

    async def test_thinking_wrappers_work_for_interpretation_wording_verdict_and_tasks(self):
        self.replies.extend([
            '<|channel>thought\nAn example is {"action":"book"}.<channel|>\n'
            '<reasoning>Other considerations.</reasoning>\n'
            'Here is the result:\n```JSON\n{"action":"none","facts":[]}\n```\n',
            [{"type": "reasoning", "text": "private"}, {"type": "text", "text": "an ordinary reply."}],
            '<thinking>review</thinking>\n```\nYES.\n```',
            '<analysis>private</analysis> Result: {"decision":"continue"}',
        ])
        result, _ = await self.language.interpret(
            {"history": []}, {"body": "what do you think?", "at": datetime.now(UTC)},
        )
        self.assertEqual(result, {"action": "none"})
        self.assertEqual(await self.language.render({}, "reply"), "an ordinary reply.")
        self.assertEqual(await self.language.ask("decide", {}, task="decision"), {"decision": "continue"})

    async def test_vision_uses_the_same_answer_parser(self):
        self.world.cfg["optional_models"] = True
        answer = dict.fromkeys(FIELDS, "") | {"subjects": "a cat", "confidence": 0.95}
        self.replies.append("thought\nCheck the image.<channel|>\n```json\n" + json.dumps(answer) + "\n```")
        vision = Vision(self.language, type("Public", (), {"get": AsyncMock(return_value=b"pixels")})())
        vision.capable = AsyncMock(return_value=True)
        with patch("celine.vision.normalize", return_value=b"normalized"):
            result = await vision.inspect(
                {"id": "fixture", "url": "https://example.invalid/cat.png", "size": 120, "type": "image/png"},
                "what's in this?",
            )
        self.assertEqual(result["subjects"], "a cat")
        self.assertEqual(result["coverage"], "visual interpretation")

    async def test_drawing_intent_can_recover_and_respects_non_requests(self):
        latest = "celine, draw me a cat using excalidraw"
        self.replies.extend([
            '{"action":"none","visual":{"action":"create","evidence":"invented text"}}',
            '<|channel>thought\nDirect request.<channel|>' + json.dumps({
                "visual": {"action": "create", "evidence": latest},
            }),
        ])
        context = {"history": [], "visual_artifacts": []}
        msg = {"body": latest, "at": datetime.now(UTC)}
        result, _ = await self.language.interpret(context, msg)
        self.assertEqual(result["visual"], {"action": "create", "evidence": latest})
        for body in (
            "I wonder whether AI can draw cats.",
            "Someone told me to draw a cat.",
            "Don't draw anything.",
            "Imagine if you could draw a cat.",
        ):
            with self.subTest(body=body):
                self.replies.extend(['{"action":"none","facts":[]}', '{"visual":null}'])
                result, _ = await self.language.interpret(context, {**msg, "body": body})
                self.assertNotIn("visual", result)

    async def test_saved_drawing_does_not_authorize_a_resend(self):
        context = {
            "history": [{"role": "celine", "body": "here's version 1 of the drawing."}],
            "visual_artifacts": [{"artifact": "a" * 32, "version": 1}],
        }
        for latest, recovered in [("thanks!", False), ("show me what you're studying", True)]:
            with self.subTest(latest=latest):
                visual = {"action": "show", "evidence": latest}
                ordinary = '{"action":"none","social":"REPLY"}'
                if recovered:
                    self.replies.extend(["invalid json", json.dumps({"visual": visual}), "NO", ordinary])
                else:
                    self.replies.extend([json.dumps({"action": "none", "visual": visual}), "NO"])
                msg = {"body": latest, "at": datetime.now(UTC)}
                result, _ = await self.language.interpret(context, msg)
                self.assertNotIn("visual", result)
                self.assertEqual(self.replies, [])

        latest = "can you send the editable one too?"
        self.replies.extend([json.dumps({"action": "none", "visual": {
            "action": "show", "evidence": latest, "editable": True,
        }}), "YES"])
        result, _ = await self.language.interpret(context, {"body": latest, "at": datetime.now(UTC)})
        self.assertEqual(result["visual"], {
            "action": "show", "evidence": latest, "editable": True, "artifact": "a" * 32,
        })

    async def test_rejected_resend_recovers_ordinary_cognition(self):
        latest = "what are you reading?"
        context = {"history": [], "visual_artifacts": [{"artifact": "a" * 32, "version": 1}],
                   "cognitive_version": 1}
        self.replies.extend([
            json.dumps({"action": "none", "visual": {"action": "show", "evidence": latest}}),
            "NO",
            json.dumps({"action": "none", "social": "REPLY", "cognition": {
                "interpretation": "They asked about my reading.", "motivation": "Answer their question.",
                "purpose": "Share what I am reading.", "points": ["A chapter about attention."],
            }}),
        ])
        result, _ = await self.language.interpret(context, {"body": latest, "at": datetime.now(UTC)})
        self.assertNotIn("visual", result)
        self.assertEqual(result["cognition"]["points"], ["A chapter about attention."])
        self.assertNotIn("visual_artifacts", json.loads(self.requests[-1]["messages"][-1]["content"]))

    def test_extractor_rejects_truncated_ambiguous_or_non_object_answers(self):
        self.assertEqual(
            model_object('Final answer: {"label":"literal <think> } [ \\"quote\\""}'),
            {"label": 'literal <think> } [ "quote"'},
        )
        self.assertEqual(
            model_object('An example I considered: {"action":"book"}\nFinal answer: {"action":"none"}'),
            {"action": "none"},
        )
        for candidate in (
            '<think>private {"action":"none"}',
            '{"action": {"name":"create"}',
            '[{"action":"create"}]',
            '{"action":"none"} {"action":"create"}',
            '{"action":"none","action":"create"}',
            '{"score":NaN}',
            '{"score":1e999}',
        ):
            with self.subTest(candidate=candidate), self.assertRaises(InvalidModelOutput):
                model_object(candidate)

    async def test_kobold_uses_closed_grammars(self):
        self.language.model = "koboldcpp/fixture"
        self.replies.extend(['{"action":"none","facts":[]}', "another chapter.", "YES"])
        action, _ = await self.language.interpret(
            {"history": []}, {"body": "what are you doing?", "at": datetime.now(UTC)}
        )
        self.assertEqual(
            await self.language.render({"selected_action": action}, "reply"), "another chapter."
        )
        self.assertIn("ordinary", self.requests[0]["grammar"])
        self.assertNotIn("response_format", self.requests[0])
        self.assertEqual(self.requests[2]["grammar"], 'root ::= "YES" | "NO"')

    async def test_routes_in_outbound_requests(self):
        with patch.dict(
            "os.environ",
            {"CELINE_READING_MODEL": "reader", "CELINE_REFLECTION_MODEL": "reflector"},
            clear=True,
        ):
            for task, expected in (
                ("reading", "reader"),
                ("discovery", "reader"),
                ("shared_reading", "reader"),
                ("reflection", "reflector"),
                ("decision", "fixture"),
            ):
                self.replies.append("{}")
                await self.language.ask("choose", {}, task=task)
                self.assertEqual(self.requests[-1]["model"], expected)
        with patch.dict("os.environ", {}, clear=True):
            self.replies.append("{}")
            await self.language.ask("read", {}, task="reading")
            self.assertEqual(self.requests[-1]["model"], "fixture")

    async def test_interpretation_rejects_final_wording(self):
        self.replies.append('{"action":"none","text":"say this","facts":[]}')
        with self.assertRaises(InvalidModelOutput):
            await self.language.interpret(
                {"history": []}, {"body": "what happened?", "at": datetime.now(UTC)}
            )

    async def test_existing_dm_and_paired_guild_allowlists(self):
        settings = {
            "CELINE_ALLOWED_USER_ID": "7",
            "CELINE_ALLOWED_DM_CHANNEL_ID": "9",
            "CELINE_ALLOWED_GUILDS": "10",
            "CELINE_ALLOWED_CHANNELS": "11",
        }
        with patch.dict("os.environ", settings, clear=True):
            bridge = Bridge(None, Engine(self.world, "test"), self.http)
            for user, channel, guild, expected in [
                ("7", "9", None, True),
                ("8", "9", None, False),
                ("7", "9", "10", False),
                ("7", "11", "10", True),
                ("7", "11", "12", False),
            ]:
                self.assertEqual(
                    bridge.allowed({"author": user, "channel": channel, "guild": guild}), expected
                )
            await bridge.close()
