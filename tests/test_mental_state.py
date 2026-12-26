from datetime import timedelta
from unittest.mock import AsyncMock

from celine import epistemics, mental_state, world_experience
from celine.db import event
from celine.knowledge import link, remember, retrieve
from celine.workers import Workers
from celine.world import DAY
from tests import test_pipeline


class SubjectivePipeline(test_pipeline.DatabaseCase):
    async def drain_cognition(self):
        for _ in range(80):
            if not await mental_state.work(self.c, self.world, self.t):
                return
        self.fail("cognitive queue did not drain")

    async def test_same_message_has_different_meaning_after_different_experiences(self):
        async def interpret(snapshot, msg):
            thought = snapshot["subjective_state"]["attention"]["text"]
            return {
                "action": "none",
                "social": "ACKNOWLEDGE",
                "cognition": {
                    "interpretation": "The participant asks what remains on my mind.",
                    "motivation": "Talk about the experience that still occupies my attention.",
                    "purpose": "Share one remembered assessment.",
                    "points": [thought],
                },
            }, []

        self.model.interpret = interpret
        original_time = self.t
        for domain in ("attention", "reasoning", "uncertainty"):
            txn = self.c.transaction()
            await txn.start()
            try:
                self.t = original_time
                origin = await event(self.c, self.t, "test.assessment")
                await self.c.execute(
                    """INSERT INTO experience(identity,origin,kind,occurred_at,facts,outcome,significance,evidence_refs)
                    VALUES($1,$2,'session',$3,$4,'{}',1,ARRAY[$2::bigint])""",
                    f"test:{domain}",
                    origin,
                    self.t,
                    {"domain": domain},
                )
                await self.drain_cognition()
                await self.receive("what stayed with you today?")
                await self.process()
                appraisal = await self.c.fetchval(
                    """SELECT t.appraisal FROM cognitive_transition t JOIN cognitive_event e
                    ON e.id=t.event_id WHERE e.kind='participant_message'"""
                )
                self.assertEqual(
                    appraisal["points"], [f"Completed an assessment in {domain}"]
                )
            finally:
                await txn.rollback()

    async def test_engagement_resumes_the_interrupted_activity_with_provenance(self):
        self.t = next(
            slot.start + timedelta(minutes=1)
            for slot in self.world.day(self.t.astimezone(self.world.zone).date() + DAY)
            if slot.kind == "read"
        )
        reading = await self.tick()
        self.assertEqual(reading["kind"], "read")
        await self.receive("hey, do you have a little time?")
        self.assertEqual((await self.tick())["id"], reading["id"])
        await self.process()
        self.assertEqual((await self.tick())["kind"], "talk")
        self.t += timedelta(minutes=self.world.cfg["conversation_minutes"], seconds=1)
        resumed = await self.tick()
        self.assertEqual(resumed["kind"], reading["kind"])
        self.assertEqual(resumed["reason"], reading["reason"])
        self.assertEqual(
            await self.c.fetchval(
                "SELECT ref FROM event WHERE kind='activity.resumed'"
            ),
            str(reading["id"]),
        )

    async def test_semantic_evidence_and_intention_survive_a_new_worker(self):
        self.world.cfg["memory_limit"] = 1
        scope = ("7", "9")
        for index in range(12):
            origin = await event(self.c, self.t, "test.observed")
            mid = await remember(
                self.c,
                key=f"test:{index}",
                kind="fact",
                origin=origin,
                at=self.t,
                topic=f"fixture {index}",
                fact="wheel throwing" if index == 0 else "hiking trip",
                confidence=1,
                importance=0.8,
                author=scope[0],
                channel=scope[1],
                embedding=[1, 0] if index == 0 else [0, 1],
            )
            if index == 0:
                selected = mid
        self.assertNotEqual(
            (await retrieve(self.c, *scope, "hiking", self.t, 1))[0]["id"], selected
        )
        self.worker.experience = AsyncMock()
        self.worker.experience.perceive.return_value = []
        self.model.embed = AsyncMock(return_value=[1, 0])

        async def interpret(snapshot, msg):
            self.assertEqual(snapshot["reported_facts"][0]["id"], selected)
            return {
                "action": "none",
                "social": "ACKNOWLEDGE",
                "cognition": {
                    "interpretation": "The conversational cue recalls a shared subject.",
                    "motivation": "Recognize the shared history.",
                    "purpose": "Connect the cue with the previous subject.",
                    "points": ["Recall wheel throwing."],
                    "memory_ids": [selected],
                    "relation": "There is a shared interest in wheel throwing.",
                },
            }, []

        self.model.interpret = interpret
        msg, _ = await self.receive("that thing we talked about")
        await self.process()
        sealed = await self.c.fetchrow(
            """SELECT t.memory_ids,t.action,o.cognition_id FROM outbox o
            JOIN cognitive_transition t ON t.event_id=o.cognition_id WHERE o.ref=$1""",
            msg["id"],
        )
        self.assertEqual(sealed["memory_ids"], [selected])
        self.assertEqual(sealed["action"], "ACKNOWLEDGE")
        self.assertNotEqual((await self.tick())["kind"], "talk")
        recovered = Workers(
            self.pool, self.e, self.model, self.transport, lambda: self.t
        )
        self.assertTrue(await recovered.outbox(self.c))
        given = self.model.generated[-1][1]["communicative_decision"]
        self.assertEqual(given["evidence"][0]["fact"], "wheel throwing")
        self.assertEqual(given["points"], ["Recall wheel throwing."])
        self.assertTrue(
            (await mental_state.snapshot(self.c, self.t, scope))["relational_state"][
                "relationship"
            ]
        )
        other = await mental_state.snapshot(self.c, self.t, ("8", "9"))
        self.assertEqual(other["relational_state"], {})
        self.assertEqual(other["active_memories"], [])
        self.assertFalse(await recovered.inbox(self.c))

    async def test_containment_followup_changes_a_later_trial_without_a_participant(
        self,
    ):
        start = self.world.day(
            self.t.astimezone(self.world.zone).date() + timedelta(days=1)
        )[0].start
        for offset in range(4):
            target = start + offset * DAY
            self.t = target
            await self.tick()
            slot = next(
                s
                for s in self.world.day(target.astimezone(self.world.zone).date())
                if s.kind == "session"
            )
            self.t = slot.end
            await self.tick()
            await self.drain_cognition()
            if not offset:
                seed = await self.c.fetchrow(
                    "SELECT * FROM experience WHERE kind='session' ORDER BY id DESC LIMIT 1"
                )
                async with self.c.transaction():
                    await world_experience.request_followup(
                        self.c,
                        self.world,
                        seed,
                        {
                            "unresolved_question": "Does removing the timer change performance?",
                            "preferred_action": "CONTINUE_READING",
                            "interpretation": "Compare a matched trial with a different time limit.",
                            "significance": 0.85,
                        },
                        self.t,
                    )
        trial = await self.c.fetchrow(
            """SELECT x.facts,x.outcome,g.status FROM assessment_followup f
            JOIN experience x ON x.origin=f.completed_by JOIN goal g ON g.id=f.goal_id"""
        )
        self.assertEqual(trial["facts"]["condition"], "untimed")
        self.assertEqual(trial["facts"]["comparison_origin"], seed["origin"])
        self.assertEqual(trial["status"], "COMPLETED")
        self.assertAlmostEqual(
            trial["outcome"]["compared_with"], seed["outcome"]["performance"], places=6
        )
        self.assertGreater((await mental_state.load(self.c, self.t))[0], 3)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM inbound"), 0)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM outbox"), 0)

    async def test_belief_revision_is_activated_from_evidence(self):
        provenance = await event(self.c, self.t, "test.observed")
        prior = await remember(
            self.c,
            key="belief",
            kind="opinion",
            origin=provenance,
            at=self.t,
            topic="comparability",
            fact="The results appear comparable.",
            confidence=0.8,
            importance=0.8,
        )
        evidence = await remember(
            self.c,
            key="source",
            kind="fact",
            origin=provenance,
            at=self.t,
            topic="conditions",
            fact="One trial used a different time limit.",
            confidence=0.9,
            importance=0.8,
        )
        await link(
            self.c, prior, evidence, "CONTRADICTS", provenance, 0.85, self.t,
            evidence=epistemics.Evidence(
                "observation", "Recorded a different time limit", 2, f"observation:{provenance}",
            ),
        )
        await self.drain_cognition()
        context = await mental_state.snapshot(self.c, self.t, mental_state.PRIVATE)
        self.assertEqual(context["active_memories"][0]["id"], prior)
        self.assertLess(context["active_memories"][0]["confidence"], 0.8)
        self.assertFalse(await mental_state.work(self.c, self.world, self.t))

    async def test_late_transition_keeps_newer_attention_and_rejects_stale_version(
        self,
    ):
        versions = {"private": 0, "scoped": 0}
        for name, occurred in (("new", self.t), ("old", self.t - DAY)):
            async with self.c.transaction():
                eid = await mental_state.queue(
                    self.c, name, "test", None, occurred, self.t
                )
                ready = await mental_state.lock(
                    self.c, versions, mental_state.PRIVATE, self.t
                )
                if name == "old":
                    self.assertFalse(ready)
                    versions = {"private": 1, "scoped": 1}
                    ready = await mental_state.lock(
                        self.c, versions, mental_state.PRIVATE, self.t
                    )
                self.assertTrue(ready)
                for expected in (True, False):
                    self.assertEqual(
                        await mental_state.commit(
                            self.c,
                            eid,
                            "test",
                            mental_state.PRIVATE,
                            versions,
                            {"interpretation": name},
                            "INTEGRATE",
                            self.t,
                            occurred,
                        ),
                        expected,
                    )
        version, state = await mental_state.load(self.c, self.t)
        self.assertEqual(version, 2)
        self.assertEqual(state["attention"]["text"], "new")
