import asyncio
import base64
import json
import os
import unittest
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import aiohttp
from aiohttp import web
from PIL import Image, ImageDraw

from celine import visual, visual_store as store
from celine.bridge import Bridge
from celine.db import count, event
from celine.language import Character, Language, ModelBudgetExceeded
from celine.workers import AttachmentReceipt, DeliveryError
from celine.world import Slot
from tests import test_pipeline


SPEC = {
    "type": "flowchart",
    "title": "Conditions and observations",
    "nodes": [
        {"id": "conditions", "label": "Assessment conditions"},
        {"id": "outcome", "label": "Observed result"},
    ],
    "edges": [{"from": "conditions", "to": "outcome", "status": "hypothesis"}],
}
PROPOSAL = {
    "purpose": "Trace a sequence.",
    "benefit": "Make the dependencies visible.",
    "visual_advantage": "The same branch is shared.",
    "reason": "Make the original relationship explicit.",
    "summary": "A small diagram relating conditions and outcomes.",
    "uncertainty": ["The relationship is tentative."],
    "specification": SPEC,
}
CAT = json.loads((Path(__file__).with_name("fixtures") / "cat-sketch.json").read_text(encoding="utf-8"))


class Specifications(unittest.TestCase):
    def test_sketch_bounds_and_styles(self):
        cfg = {"visual_scene_elements": 64, "visual_creative": True}
        self.assertEqual(visual.specification(CAT, cfg), CAT)
        first = CAT["primitives"][0]
        for changes in ({"fill": "url(https://example.invalid)"}, {"opacity": 120},
                        {"width": 1.1}, {"points": [[0, 0], [1, 1]]}, {"closed": True}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                visual.specification({**CAT, "primitives": [{**first, **changes}]}, cfg)
        with self.assertRaises(ValueError):
            visual.specification(CAT, {**cfg, "visual_scene_elements": 24})

    def test_measurements_are_supplied_by_the_application(self):
        values = [{"label": "first", "value": 73}, {"label": "second", "value": 84.5}]
        cfg = {"visual_scene_elements": 16}
        spec = {"type": "line", "title": "Scores"}
        self.assertEqual(visual.specification(spec, cfg, authoritative=values)["values"], values)
        with self.assertRaises(ValueError):
            visual.specification({**spec, "values": [{"label": "first", "value": 99}]}, cfg, authoritative=values)
        with self.assertRaises(ValueError):
            visual.specification(spec, cfg, authoritative=values[:1])

    def test_participant_intent_requires_literal_evidence_and_visible_history(self):
        with self.assertRaises(ValueError):
            visual.validate_turn({"action": "create", "evidence": "draw this"}, "what is it?", {})
        with self.assertRaises(ValueError):
            visual.validate_turn(
                {"action": "show", "evidence": "show it", "artifact": "a" * 32}, "show it", {},
            )

    def test_import_rejects_unsafe_sources(self):
        scene = {"type": "excalidraw", "version": 2,
                 "elements": [{"id": "foo", "type": "iframe", "link": "https://example.test"}]}
        with self.assertRaises(ValueError):
            visual.load_scene(json.dumps(scene).encode(), 10)


class DiscordMultipart(unittest.IsolatedAsyncioTestCase):
    async def test_payload_keeps_nonce_and_records_discord_attachment_id(self):
        sent = {}

        class Response:
            status = 200
            headers = {}

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            def raise_for_status(self):
                pass

            async def json(self):
                return {"id": "message-id", "attachments": [{"filename": "drawing.png", "id": "file-id"}]}

        def post(url, **kwargs):
            sent.update(url=url, **kwargs)
            return Response()

        bridge = SimpleNamespace(allowed=lambda row: True, rate_until=0,
                                 session=SimpleNamespace(post=post))
        row = {"channel": "9", "reason": "reply", "ref": "4",
               "delivery_attachments": [("drawing.png", "image/png", b"test-preview")]}
        with patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "fixture"}):
            receipt = await Bridge.deliver(bridge, row, "here is the drawing.", "42")
        self.assertEqual(receipt, AttachmentReceipt("message-id", ("file-id",)))
        self.assertEqual(sent["url"], "https://discord.com/api/v10/channels/9/messages")
        self.assertNotIn("json", sent)

        class Writer:
            data = bytearray()

            async def write(self, chunk):
                self.data.extend(chunk)

        writer = Writer()
        await sent["data"]().write(writer)
        self.assertIn(b'name="payload_json"', writer.data)
        self.assertIn(b'"nonce": "42", "enforce_nonce": true', writer.data)
        self.assertIn(b'name="files[0]"; filename="drawing.png"', writer.data)


class VisualPipeline(test_pipeline.DatabaseCase):
    async def test_flowchart_conversation_burst_and_restart(self):
        from celine.workers import Workers

        sent, snapshots = [], []
        async def deliver(row, body, nonce):
            files = row.get("delivery_attachments", [])
            sent.append((body, len(files)))
            return AttachmentReceipt(nonce, tuple(nonce + str(i) for i in range(len(files))))

        async def ask(instruction, data, **options):
            if options.get("task") == "visual_reply":
                if data["previous"]:
                    return {**PROPOSAL, "specification": {"operations": [
                        {"op":"upsert_node", "node":{"id":"outcome","label":"New outcome"}}]}}
                return PROPOSAL
            if options.get("verdict"):
                return {"valid": True}
            if options.get("voice"):
                snapshots.append(data)
                return {"text": "the outcome follows the conditions." if "outcome?" in data["latest"] else "okay."}
            latest = data["latest"]
            if latest.startswith(("draw", "rename")):
                return {"action":"none", "visual":{"action":"create" if latest.startswith("draw") else "revise",
                                                    "evidence":latest}}
            return {"action":"none", "social":"REPLY", "cognition":{
                "interpretation":"A question.", "motivation":"Answer.", "purpose":"Respond.", "points":["Answer directly."]}}

        self.transport.deliver = deliver
        async with aiohttp.ClientSession() as session:
            language = Language(session, "http://unused", "fixture", Character(), self.world, 5)
            language.ask = ask
            self.worker.language = language
            for index, prompt in enumerate(("hello", "draw an Excalidraw flowchart", "how are you?",
                                            "what leads to the outcome?", "rename the outcome to New outcome",
                                            "what are you reading?", "one", "back again")):
                if index == 7:
                    await self.pool.release(self.c)
                    self.c = await self.pool.acquire()
                    await self.c.execute("SET search_path TO " + self.schema)
                    self.worker = Workers(self.pool, self.e, language, self.transport, lambda: self.t)
                    self.assertFalse(await self.worker.outbox(self.c))
                await self.receive(prompt)
                if index == 6:
                    await self.receive("two")
                    await self.receive("three")
                await self.process()
                if index in (1, 4):
                    if os.getenv("CELINE_TEST_RENDERER"):
                        renderer = store.Renderer(self.world, session, lambda: self.t)
                        renderer.url = os.environ["CELINE_TEST_RENDERER"]
                        self.assertTrue(await renderer.work(self.c))
                    else:
                        await self.complete()
                self.assertTrue(await self.worker.outbox(self.c))
        self.assertEqual([n for _, n in sent], [0,1,0,0,1,0,0,0])
        self.assertEqual(snapshots[3]["visual_artifacts"][0]["title"], SPEC["title"])
        self.assertEqual(snapshots[6]["latest"], "one\ntwo\nthree")
        self.assertEqual(snapshots[-1]["visual_artifacts"][0]["version"], 2)
        self.assertEqual(await self.c.fetchval("SELECT specification->'nodes'->1->>'label' FROM visual_revision WHERE number=2"), "New outcome")

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.world.cfg["visual_enabled"] = True
        self.world.cfg["visual_sharing"] = False
        self.renderer = store.Renderer(self.world, None, lambda: self.t)
        self.target = {"author": "7", "channel": "9", "guild": None}

    async def origin(self, actor="world"):
        return await event(self.c, self.t, "visual.test.evidence", actor=actor)

    async def queue(self, *, target=None, previous=None, effort=0, spec=SPEC, experience=None):
        async with self.c.transaction():
            return await store.queue(
                self.c, self.world.cfg, origin=await self.origin(target["author"] if target else "world"),
                at=self.t, target=target, previous=previous, effort=effort, specification=spec,
                purpose=PROPOSAL["purpose"], summary=PROPOSAL["summary"], reason=PROPOSAL["reason"],
                evidence=[], experience=experience,
            )

    def result(self, job):
        with BytesIO() as buffer:
            image = Image.new("RGB", (80, 80), "white")
            ImageDraw.Draw(image).rectangle((10, 10, 50, 50), fill="black")
            image.save(buffer, "PNG")
            png = buffer.getvalue()
        scene = {"type": "excalidraw", "version": 2, "elements": [{"id": "fixture", "type": "rectangle"}]}
        raw = store.encoded(scene)
        return store.outputs({
            "request_id": job["id"], "schema_version": 1, "status": "ok",
            "engine": "excalidraw-0.18.1", "dimensions": {"width": 80, "height": 80},
            "artifacts": {
                "png": {"data": base64.b64encode(png).decode(), "sha256": store.digest(png)},
                "excalidraw": {"data": raw.decode(), "sha256": store.digest(raw)},
            },
        }, job["id"], self.world.cfg)

    async def complete(self):
        job = await self.renderer.claim(self.c, self.t)
        self.assertIsNotNone(job)
        await self.renderer.complete(self.c, job, self.result(job))
        return job["id"]

    async def test_requested_drawing_waits_for_pinned_preview_and_records_receipt(self):
        self.model.action = {"action": "none", "visual": {"action": "create", "evidence": "draw a chart"}}

        async def ask(*args, **kwargs):
            return PROPOSAL

        async def send(row, body, nonce):
            files = row["delivery_attachments"]
            self.assertEqual(len(files), 1)
            self.assertTrue(files[0][2].startswith(b"\x89PNG"))
            return AttachmentReceipt(nonce, ("attachment-id",))

        self.model.ask = ask
        self.transport.deliver = send
        await self.receive("please draw a chart")
        self.t += timedelta(seconds=10)
        await self.worker.inbox(self.c)
        key = await self.c.fetchval("SELECT visual_revision_id FROM outbox")
        self.assertIsNotNone(key)
        await self.worker.outbox(self.c)
        self.assertEqual(await self.c.fetchval("SELECT error FROM outbox"), "awaiting_visual")
        self.assertEqual(await self.complete(), key)
        await self.worker.outbox(self.c)
        self.assertEqual(await self.c.fetchval("SELECT state FROM outbox"), "sent")
        self.assertEqual(await self.c.fetchval("SELECT attachment_receipts FROM outbox"), ["attachment-id"])
        self.assertEqual(await self.c.fetchval("SELECT visual_revision_id FROM outbox"), key)

    async def test_rejected_attachment_gets_a_text_reply_and_saved_drawing(self):
        self.model.action = {"action": "none", "visual": {"action": "create", "evidence": "draw a chart"}}

        async def ask(*args, **kwargs):
            return PROPOSAL

        fallback = []

        async def send(row, body, nonce):
            if row.get("delivery_attachments"):
                raise DeliveryError("attachment_rejected")
            fallback.append(body)
            return nonce

        self.model.ask = ask
        self.transport.deliver = send
        await self.receive("please draw a chart")
        self.t += timedelta(seconds=10)
        await self.worker.inbox(self.c)
        revision = await self.complete()
        await self.worker.outbox(self.c)
        self.assertEqual(await self.c.fetchval("SELECT error FROM outbox"), "attachment_rejected")
        await self.worker.outbox(self.c)
        self.assertEqual(fallback, ["i saved the drawing, but discord rejected the attachment."])
        self.assertEqual(await self.c.fetchval("SELECT state FROM outbox"), "sent")
        self.assertTrue(await self.c.fetchval("SELECT preview IS NOT NULL FROM visual_revision WHERE id=$1", revision))

    async def test_drawing_budget_failures_are_specific(self):
        self.model.action = {"action": "none", "visual": {"action": "create", "evidence": "draw a cat"}}

        async def exhausted(*args, **kwargs):
            raise ModelBudgetExceeded("daily drawing model budget")

        self.model.ask = exhausted
        msg, _ = await self.receive("please draw a cat")
        self.t += timedelta(seconds=10)
        await self.worker.inbox(self.c)
        self.assertIn("drawing model budget", await self.c.fetchval("SELECT body FROM outbox WHERE ref=$1", msg["id"]))
        for _ in range(self.world.cfg["visual_daily_renders"]):
            await count(self.c, self.t.astimezone(self.world.zone), "visual.render")
        msg, _ = await self.receive("please draw a cat")
        self.t += timedelta(seconds=10)
        await self.worker.inbox(self.c)
        self.assertIn("drawing render budget", await self.c.fetchval("SELECT body FROM outbox WHERE ref=$1", msg["id"]))
        self.assertFalse(await self.c.fetchval("SELECT EXISTS(SELECT 1 FROM visual_render_job)"))

    async def test_scope_history_failed_revision_and_active_delivery_retention(self):
        first = await self.queue(target=self.target)
        self.assertEqual(await self.complete(), first)
        matches = await visual.recall(self.c, self.world, self.target, self.t, "conditions")
        self.assertEqual(matches[0]["versions"], [1])
        self.assertEqual(await visual.recall(self.c, self.world, {**self.target, "channel": "10"}, self.t, ""), [])
        self.assertEqual(await visual.recall(self.c, self.world, {**self.target, "guild": "1"}, self.t, ""), [])

        new_spec = {**SPEC, "title": "A revised assessment"}
        second = await self.queue(target=self.target, previous=first, spec=new_spec)
        self.assertIsNotNone(second)
        self.assertIsNone(await self.queue(target=self.target, previous=first, spec={**SPEC, "title": "Competing revision"}))
        self.assertIsNone(await self.queue(previous=first, spec={**SPEC, "title": "Illicit scope change"}))
        job = await self.renderer.claim(self.c, self.t)
        await self.renderer.fail(self.c, job, store.RenderFailure("test_failure"))
        self.assertEqual(await self.c.fetchval("SELECT current_revision FROM visual_artifact"), first)

        third = await self.queue(target=self.target, previous=first, spec=new_spec)
        self.assertEqual(await self.complete(), third)
        earlier = await visual.historical(self.c, self.target, {"artifact": first, "number": 1})
        self.assertEqual(earlier["id"], first)
        self.assertEqual(earlier["scene"]["type"], "excalidraw")
        await self.c.execute(
            """INSERT INTO outbox(id,author,channel,reason,ref,due,expires,state,visual_revision_id)
            VALUES('retain','7','9','reply','original',$1,$1,'uncertain',$2)""",
            self.t, first,
        )
        async with self.c.transaction():
            await store.cleanup(self.c, self.world.cfg, self.t + timedelta(days=120))
        self.assertEqual(await self.c.fetchval("SELECT current_revision FROM visual_artifact"), third)
        self.assertTrue(await self.c.fetchval("SELECT ready_at IS NOT NULL FROM visual_revision WHERE id=$1", first))

    async def test_renderer_outages_lease_recovery_and_no_false_delivery(self):
        key = await self.queue(target=self.target)
        abandoned = await self.renderer.claim(self.c, self.t)
        self.assertIsNotNone(abandoned)
        self.t += timedelta(minutes=1)
        retried = await self.renderer.claim(self.c, self.t)
        self.assertNotEqual(abandoned["lease_token"], retried["lease_token"])
        await self.renderer.complete(self.c, abandoned, self.result(abandoned))
        self.assertIsNone(await self.c.fetchval("SELECT current_revision FROM visual_artifact"))
        for _ in range(2):
            await self.renderer.fail(self.c, retried, store.RenderFailure("renderer_unavailable", retry=True))
            self.t += timedelta(minutes=5)
            await self.tick()
            retried = await self.renderer.claim(self.c, self.t)
        self.assertIsNotNone(retried)
        await self.renderer.complete(self.c, retried, self.result(retried))
        self.assertEqual(await self.c.fetchval("SELECT current_revision FROM visual_artifact"), key)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM visual_revision"), 1)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM outbox"), 0)

    async def test_private_work_resumes_across_protected_time_and_retains_new_evidence(self):
        start = datetime(2026, 11, 24, 4, 18, tzinfo=UTC)
        self.t = start
        await self.tick()
        origin, pending = await self.reading("reading-1", "The variables can change separately.")

        async def ask(*args, **kwargs):
            return {"action": "create", "effort": "moderate", "drawing": PROPOSAL}

        self.model.ask = ask
        await visual.plan_autonomous(self.c, self.world, self.model, pending, self.t)
        self.assertEqual(await self.c.fetchval("SELECT state FROM visual_render_job"), "draft")
        # Carry the remaining effort across a protected assessment.
        self.t += timedelta(minutes=1)
        end = self.t + timedelta(minutes=40)
        original = self.world.routine

        def routine(at):
            if at < start + timedelta(minutes=4):
                return Slot("review", at, start + timedelta(minutes=4), "fixture study notes")
            if at < start + timedelta(minutes=10):
                return Slot("session", at, start + timedelta(minutes=10), "fixture assessment")
            if at < end:
                return Slot("review", at, end, "fixture review")
            return original(at)

        with patch.object(self.world, "routine", side_effect=routine):
            await self.c.execute(
                "UPDATE world SET needs=$1", {"energy": .7, "attention": .8, "load": .1,
                                              "rest": .2, "curiosity": .7, "social": .1},
            )
            self.assertEqual((await self.tick())["kind"], "draw")
            self.t = start + timedelta(minutes=5)
            self.assertEqual((await self.tick())["kind"], "session")
            remaining = await self.c.fetchval("SELECT remaining_seconds FROM visual_render_job")
            self.assertTrue(0 < remaining < 900)
            checkpoint = await self.c.fetchval("SELECT checkpoint FROM visual_render_job")
            self.assertTrue(checkpoint["remaining"])
            self.t = start + timedelta(minutes=11)
            self.assertEqual((await self.tick())["kind"], "draw")
            self.t = start + timedelta(minutes=27)
            await self.tick()
        self.assertEqual(await self.c.fetchval("SELECT state FROM visual_render_job"), "pending")
        first = await self.complete()
        self.assertTrue(await self.c.fetchval("SELECT author IS NULL FROM visual_artifact"))
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM outbox"), 0)
        self.assertEqual(await visual.recall(self.c, self.world, self.target, self.t, "conditions"), [])
        for _ in range(3):
            self.t += timedelta(days=1)
            await self.tick()
        self.assertEqual(await self.c.fetchval("SELECT current_revision FROM visual_artifact"), first)

        new_origin, pending = await self.reading("reading-2", "Practice may affect the apparent result.")

        async def revise(*args, **kwargs):
            drawing = {**PROPOSAL, "reason": "Represent a possible practice effect.",
                       "specification": {"operations": [{"op": "upsert_node", "node": {
                           "id": "practice", "label": "Prior practice", "status": "hypothesis",
                       }}]}}
            return {"action": "revise", "effort": "brief", "drawing": drawing}

        self.model.ask = revise
        await visual.plan_autonomous(self.c, self.world, self.model, pending, self.t)
        draft = await self.c.fetchval("SELECT id FROM visual_render_job WHERE state='draft'")
        self.assertIsNotNone(draft)
        self.assertEqual(await self.c.fetchval("SELECT previous_id FROM visual_revision WHERE id=$1", draft), first)
        self.assertEqual(set(await self.c.fetchval(
            "SELECT array_agg(origin) FROM visual_evidence WHERE revision_id=$1", draft,
        )), {origin, new_origin})
        self.assertEqual(await self.c.fetchval("SELECT current_revision FROM visual_artifact"), first)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM outbox"), 0)

    async def test_forget_removes_scoped_artifacts_and_pinned_replies(self):
        private = await self.queue(spec={**SPEC, "title": "Independent"})
        scoped = await self.queue(target=self.target)
        await self.c.execute(
            """INSERT INTO outbox(id,author,channel,reason,ref,due,expires,visual_revision_id)
            VALUES('forget','7','9','reply','original',$1,$1,$2)""", self.t, scoped,
        )
        async with self.c.transaction():
            await store.erase(self.c, "7")
        self.assertEqual(await self.c.fetchval("SELECT id FROM visual_artifact"), private)
        self.assertEqual(await self.c.fetchval("SELECT id FROM visual_render_job"), private)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM outbox"), 0)

    async def reading(self, identity, claim, significance=.8):
        origin = await self.origin()
        eid = await self.c.fetchval(
            """INSERT INTO experience(identity,origin,kind,occurred_at,facts,outcome,significance,
            evidence_refs,processed_at) VALUES($1,$2,'rss',$3,$4,$5,$6,ARRAY[$2::bigint],$3)
            RETURNING id""", identity, origin, self.t, {"coverage": "abstract", "topic": "research model"},
            {"observation": {"claim": claim}}, significance,
        )
        await visual.consider(self.c, self.world, eid, origin, self.t)
        return origin, await self.c.fetchrow("SELECT * FROM event WHERE kind='visual.consider' AND cause=$1", origin)

    async def test_share_intention_waits_for_eligibility_and_checks_outreach(self):
        self.world.cfg["visual_sharing"] = True
        msg, _ = await self.receive("I'm interested in the research model.")
        await self.c.execute("UPDATE inbound SET state='done' WHERE id=$1", msg["id"])
        origin = await self.origin("7")
        await self.c.execute(
            """INSERT INTO memory(author,channel,topic,fact,source,at,confidence,origin)
            VALUES('7','9','research model',$1,$2,$3,.9,$4)""", msg["body"], msg["id"], self.t, origin,
        )
        _, reading = await self.reading("share-source", "The observations form a sequence.")
        key = await self.queue(experience=reading["detail"]["experience"])
        await self.complete()
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM outbox"), 0)
        pending = await self.c.fetchrow("SELECT * FROM event WHERE kind='visual.share'")

        async def choose(*args, **kwargs):
            return {"action": "share", "motivation": "The participant asked about this model earlier."}

        self.model.ask = choose
        await visual.evaluate_share(self.c, self.world, self.model, self.transport.allowed, pending, self.t)
        row = await self.c.fetchrow("SELECT * FROM outbox WHERE visual_revision_id=$1", key)
        self.assertEqual(row["decision"], "SHARE_ARTIFACT")
        self.assertEqual((await visual.delivery(self.c, self.world.cfg, row))[0], "ready")
        hour = self.t.astimezone(self.world.zone).hour
        await self.c.execute("INSERT INTO preference VALUES('7',$1,$2,true)", hour, (hour + 1) % 24)
        self.assertEqual((await self.worker.eligible(self.c, row, self.t)).reason, "quiet_hours")
        await self.c.execute("UPDATE preference SET outreach=false")
        self.assertEqual((await self.worker.eligible(self.c, row, self.t)).reason, "outreach_disabled")
        self.assertEqual(await visual.recall(self.c, self.world, self.target, self.t, "research"), [])

    async def test_unrelated_experience_does_not_consume_drawing_inference(self):
        _, job = await self.reading("minor", "The page repeats its title.", significance=.05)
        await visual.plan_autonomous(self.c, self.world, self.model, job, self.t)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM visual_artifact"), 0)

    async def test_assessment_dataset_uses_exact_comparable_records(self):
        async def assessment(index, value, condition, difficulty):
            origin = await self.origin()
            return await self.c.fetchrow(
                """INSERT INTO experience(identity,origin,kind,occurred_at,facts,outcome,significance,evidence_refs)
                VALUES($1,$2,'session',$3,$4,$5,.8,ARRAY[$2::bigint]) RETURNING *""",
                f"assessment-{index}", origin, self.t + timedelta(minutes=index),
                {"protocol": "fixture:attention", "condition": condition, "difficulty": difficulty},
                {"performance": value},
            )

        prior = await assessment(1, 73, "timed", .48)
        await assessment(2, 100, "untimed", .49)
        await assessment(3, 1, "timed", .82)
        latest = await assessment(4, 86.25, "timed", .5)
        measurements, evidence = await visual.assessment_data(self.c, latest)
        self.assertEqual([m["value"] for m in measurements], [73, 86.25])
        self.assertEqual(evidence, [(r["origin"], "measurement") for r in (prior, latest)])

    async def test_worker_claim_is_exclusive_and_scene_survives_connection_restart(self):
        revision = await self.queue(target=self.target)
        async with self.pool.acquire() as another:
            await another.execute("SET search_path TO " + self.schema)
            jobs = await asyncio.gather(self.renderer.claim(self.c, self.t), self.renderer.claim(another, self.t))
            unique = [job for job in jobs if job]
            self.assertEqual(len(unique), 1)
            await self.renderer.complete(self.c, unique[0], self.result(unique[0]))
        async with self.pool.acquire() as resumed:
            await resumed.execute("SET search_path TO " + self.schema)
            self.assertEqual((await visual.historical(resumed, self.target, {"artifact": revision}))["id"], revision)

    @unittest.skipUnless(os.getenv("CELINE_TEST_RENDERER"), "requires the local renderer test container")
    async def test_database_to_actual_renderer_and_back(self):
        revision = await self.queue(target=self.target)
        async with aiohttp.ClientSession() as session:
            renderer = store.Renderer(self.world, session, lambda: self.t)
            renderer.url = os.environ["CELINE_TEST_RENDERER"]
            self.assertEqual(await renderer.health(), "AVAILABLE")
            self.assertTrue(await renderer.work(self.c))
        row = await visual.historical(self.c, self.target, {"artifact": revision})
        self.assertIsNotNone(row)
        self.assertTrue(row["preview"].startswith(b"\x89PNG"))
        self.assertTrue(row["scene"]["elements"])

    @unittest.skipUnless(os.getenv("CELINE_TEST_RENDERER"), "requires the local renderer test container")
    async def test_discord_drawing_turn_revision_and_editable_file_with_thinking_provider(self):
        sent = []
        requests = []
        artwork = {**PROPOSAL, "uncertainty": [], "specification": CAT}
        revised = {**artwork, "specification": {"operations": [
            {"op": "upsert", "primitive": {"id": "left_eye", "fill": "#5C9169"}},
            {"op": "upsert", "primitive": {"id": "right_eye", "fill": "#5C9169"}},
            {"op": "upsert", "primitive": {"id": "hat_top", "shape": "rectangle", "x": 0.363, "y": 0.105,
                                           "width": 0.126, "height": 0.17, "fill": "#9466AD", "color": "#432B36",
                                           "rounded": True, "angle": 0.14}},
            {"op": "upsert", "primitive": {"id": "hat_band", "shape": "rectangle", "x": 0.357, "y": 0.215,
                                           "width": 0.127, "height": 0.037, "fill": "#654179", "color": "transparent",
                                           "rounded": True, "angle": 0.14}},
            {"op": "upsert", "primitive": {"id": "hat_brim", "shape": "ellipse", "x": 0.322, "y": 0.237,
                                           "width": 0.191, "height": 0.041, "fill": "#9466AD", "color": "#432B36",
                                           "angle": 0.14}},
        ]}}
        expected = iter([
            ("create", None), artwork, "here's the cat.", "YES",
            ("show", False), "NO", {
                "action": "none", "social": "REPLY", "cognition": {
                    "interpretation": "They asked about my reading.", "motivation": "Answer their question.",
                    "purpose": "Share what I am reading.", "points": ["A chapter about attention."],
                },
            }, "i'm reading a chapter about attention.", "YES",
            ("revise", None), "YES", revised, "here's the revised cat.", "YES",
            ("show", True), "YES", "here's the editable version.", "YES",
        ])

        async def complete(req):
            payload = await req.json()
            data = json.loads(payload["messages"][-1]["content"])
            requests.append(data)
            item = next(expected)
            if isinstance(item, tuple):
                action, editable = item
                visual_turn = {"action": action, "evidence": data["latest"]}
                if action == "create":
                    visual_turn["mode"] = "artwork"
                if editable:
                    visual_turn["editable"] = True
                item = {"action": "none", "facts": [], "visual": visual_turn}
            answer = item if isinstance(item, str) else "```json\n" + json.dumps(item) + "\n```"
            content = '<|channel>thought\nExample only: {"action":"none"}.<channel|>\n' + answer
            return web.json_response({"choices": [{"message": {"content": content}}]})

        async def send(row, body, nonce):
            files = row.get("delivery_attachments", [])
            sent.append((body, files))
            return AttachmentReceipt(nonce, tuple(f"file-{len(sent)}-{i}" for i in range(len(files))))

        self.transport.deliver = send
        provider = web.Application()
        provider.router.add_post("/chat/completions", complete)
        runner = web.AppRunner(provider)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        async with aiohttp.ClientSession() as session:
            self.worker.language = Language(
                session, f"http://127.0.0.1:{runner.addresses[0][1]}", "thinking-fixture",
                Character(), self.world, timeout_seconds=10,
            )
            renderer = store.Renderer(self.world, session, lambda: self.t)
            renderer.url = os.environ["CELINE_TEST_RENDERER"]
            for body, renders in [
                ("celine, draw me a cat using excalidraw", True),
                ("what are you reading?", False),
                ("give the cat a little hat and make its eyes green", True),
                ("send me the editable excalidraw version too", False),
            ]:
                msg, _ = await self.receive(body)
                self.t += timedelta(seconds=10)
                self.assertTrue(await self.worker.inbox(self.c))
                if renders:
                    count = len(sent)
                    self.assertTrue(await self.worker.outbox(self.c))
                    self.assertEqual(len(sent), count)
                    self.assertTrue(await renderer.work(self.c))
                self.assertTrue(await self.worker.outbox(self.c))
                self.assertEqual(
                    await self.c.fetchval("SELECT state FROM outbox WHERE ref=$1", msg["id"]), "sent",
                )

        self.assertEqual(requests[0]["latest"], "celine, draw me a cat using excalidraw")
        self.assertEqual(next(r["previous"]["title"] for r in requests if r.get("previous")), CAT["title"])
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM visual_artifact"), 1)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM visual_revision"), 2)
        self.assertEqual(sent[1], ("i'm reading a chapter about attention.", []))
        created, _, revision, editable = [files for _, files in sent]
        self.assertEqual([len(files) for files in (created, revision, editable)], [1, 1, 2])
        self.assertNotEqual(created[0][2], revision[0][2])
        self.assertEqual(revision[0][2], editable[0][2])
        scene = json.loads(editable[1][2])
        self.assertEqual(scene["type"], "excalidraw")
        self.assertEqual([e["id"] for e in scene["elements"]],
                         [f"sketch_{p['id']}" for p in CAT["primitives"]]
                         + ["sketch_hat_top", "sketch_hat_band", "sketch_hat_brim"])
        self.assertEqual(next(e for e in scene["elements"] if e["id"] == "sketch_left_eye")["backgroundColor"],
                         "#5C9169")
        self.assertFalse(any(e["type"] == "text" for e in scene["elements"]))

    @unittest.skipUnless(os.getenv("CELINE_TEST_LLM_URL") and os.getenv("CELINE_TEST_RENDERER"),
                         "requires a live test inference provider and renderer")
    async def test_live_provider_draws_distinct_subjects(self):
        previews = {}

        async def send(row, body, nonce):
            files = row["delivery_attachments"]
            self.assertTrue(files[0][0].endswith(".png"))
            previews[row["ref"]] = files[0][2]
            return AttachmentReceipt(nonce, (nonce + "-png",))

        self.transport.deliver = send
        async with aiohttp.ClientSession() as session:
            self.worker.language = Language(
                session, os.environ["CELINE_TEST_LLM_URL"], os.getenv("CELINE_TEST_LLM_MODEL"),
                Character(), self.world, timeout_seconds=120,
            )
            renderer = store.Renderer(self.world, session, lambda: self.t)
            renderer.url = os.environ["CELINE_TEST_RENDERER"]
            for name, prompt in (
                ("cat", "celine, draw me a cat using excalidraw"),
                ("dragon", "draw what you think a dragon would look like"),
                ("house-by-the-river", "can you sketch a little house by a river?"),
                ("flower", "use excalidraw to draw a flower"),
                ("bicycle", "make me a drawing of a bicycle"),
                ("abstract", "draw an abstract composition with intersecting shapes"),
            ):
                with self.subTest(subject=name):
                    msg, _ = await self.receive(prompt)
                    self.t += timedelta(seconds=10)
                    await self.worker.inbox(self.c)
                    revision = await self.c.fetchval("SELECT visual_revision_id FROM outbox WHERE ref=$1", msg["id"])
                    self.assertIsNotNone(revision, name)
                    self.assertTrue(await renderer.work(self.c))
                    await self.worker.outbox(self.c)
                    png = previews[msg["id"]]
                    self.assertTrue(png.startswith(b"\x89PNG"))
                    saved = await self.c.fetchrow("SELECT specification,scene FROM visual_revision WHERE id=$1", revision)
                    self.assertEqual(saved["specification"]["type"], "sketch")
                    self.assertFalse(any(e["id"] == "drawing_title" for e in saved["scene"]["elements"]))
                    if directory := os.getenv("CELINE_TEST_DRAWINGS_DIR"):
                        root = Path(directory)
                        root.mkdir(parents=True, exist_ok=True)
                        (root / (name + ".png")).write_bytes(png)
        self.assertEqual(len({store.digest(png) for png in previews.values()}), 6)
