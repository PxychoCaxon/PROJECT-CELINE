import os
import unittest
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from celine import abstraction, cognition, epistemics, goals, investigation, knowledge, reflection
from celine.autonomy import PLANNED_RECOVERY, advance_needs, compare_opportunities
from celine.db import event, migrate, open_pool, schedule
from celine.experience import store_item
from celine.world import Slot, World
from tests.test_pipeline import scoped_pool


class EvidencePolicy(unittest.TestCase):
    def test_source_identifiers_do_not_establish_independent_observations(self):
        item = epistemics.reading_evidence("rss:a", {
            "quote": "See the trial cited at https://doi.org/10.1234/OBS.7.",
            "quality": "limited",
            "reason": "The source reports the study without describing controls.",
        })
        self.assertEqual(item.independence_key, "work:10.1234/obs.7")
        indirect = [{"independence_key": f"work:{i}", "support": 1, "oppose": None} for i in range(5)]
        self.assertEqual(epistemics.belief_state(0.5, indirect), (0.58, "tentatively supported"))
        independent = [
            {**row, "independence_key": f"observation:{i}"}
            for i, row in enumerate(indirect[:2])
        ]
        self.assertEqual(epistemics.belief_state(0.5, independent), (0.66, "moderately supported"))
        self.assertEqual(
            epistemics.belief_state(0.5, indirect + [
                {"independence_key": "observation:7", "support": None, "oppose": 3},
            ]),
            (0.34, "contested"),
        )

    def test_reflection_requires_a_quote_from_the_named_record(self):
        candidate = dict(
            kind="contradiction", key="in:2", quote="May not reproduce.",
            topic="replication", fact="Participant disputes reproducibility.",
            confidence=0.7, importance=0.9,
        )
        records = [("in:1", "May not reproduce."), ("in:2", "That worked.")]
        with self.assertRaises(ValueError):
            reflection.selected_batch(dict(summary="", candidates=[candidate]), records)


@unittest.skipUnless(os.getenv("CELINE_TEST_URL"), "requires isolated celine_test database")
class EpistemicDatabase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.pool = await open_pool(os.environ["CELINE_TEST_URL"])
        self.assertEqual(await self.pool.fetchval("SELECT current_database()"), "celine_test")
        self.schema = "epistemic_" + uuid.uuid4().hex
        await self.pool.execute("CREATE SCHEMA " + self.schema)
        self.c = await self.pool.acquire()
        await self.c.execute("SET search_path TO " + self.schema)
        self.at = datetime(2026, 11, 23, 13, tzinfo=UTC)

    async def asyncTearDown(self):
        await self.pool.release(self.c)
        await self.pool.execute("DROP SCHEMA " + self.schema + " CASCADE")
        await self.pool.close()

    async def memory(self, key, origin, text, *, kind="rss", author=None, importance=0.8):
        return await knowledge.remember(
            self.c, key=key, kind=kind, origin=origin, at=self.at,
            topic="memory training", fact=text, confidence=0.5, importance=importance,
            author=author, channel="9" if author else None,
        )

    async def test_upgrade_revision_scope_duplicate_replay_and_interruption(self):
        for path in sorted(Path("migrations").glob("*.sql")):
            if path.name.startswith("016_"):
                break
            await self.c.execute(path.read_text())
        origin = await event(self.c, self.at, "test.initial")
        earlier = await self.memory(
            "legacy", origin, "Training improves trained tasks.", importance=0.4,
        )
        original = dict(await self.c.fetchrow("SELECT * FROM memory WHERE id=$1", earlier))
        async with self.c.transaction():
            upgrade = next(Path("migrations").glob("016_*.sql"))
            await self.c.execute(upgrade.read_text())
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM epistemic_evidence"), 0)
        legacy = dict(await self.c.fetchrow("SELECT * FROM memory WHERE id=$1", earlier))
        self.assertIsNone(legacy.pop("proposition_id"))
        self.assertEqual(original, legacy)
        duplicate = await self.memory("duplicate", origin, "Training improves trained tasks.", kind="web")
        separate = await self.memory("separate", origin, "Training improves general intelligence.")
        proposition = await epistemics.proposition(self.c, earlier)
        self.assertEqual((await epistemics.proposition(self.c, duplicate))["id"], proposition["id"])
        self.assertNotEqual((await epistemics.proposition(self.c, separate))["id"], proposition["id"])
        private = await self.memory("private", origin, "A private interpretation.", author="7")
        await knowledge.link(self.c, earlier, private, "CONTRADICTS", origin, 0.99, self.at)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM memory_link"), 0)
        for index in range(5):
            key = f"rss:report:{index}"
            await store_item(self.c, {
                "key": key, "provider": "rss", "url": f"https://example.test/{index}",
                "title": f"Report {index}", "topic": "training", "metadata": {"body": "The same study."},
            }, self.at)
            memory = await self.memory(key, origin, f"Report {index} summarizes one study.")
            quote = "The participants improved on the trained tasks, see DOI 10.1234/study."
            evidence = epistemics.reading_evidence(key, {
                "quote": quote, "quality": "limited", "reason": "A secondary report.",
            })
            await epistemics.provenance(self.c, memory, origin, "media:" + key, key, quote)
            await knowledge.link(
                self.c, earlier, memory, "SUPPORTS", origin, 0.99, self.at, evidence=evidence,
            )
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM epistemic_revision"), 1)
        self.assertAlmostEqual(await self.c.fetchval(
            "SELECT confidence FROM epistemic_proposition WHERE id=$1", proposition["id"],
        ), 0.58)
        dream = await self.memory("dream", origin, "Imagined corroboration.", kind="hypothesis")
        await knowledge.link(
            self.c, earlier, dream, "SUPPORTS", origin, 0.99, self.at,
            evidence=epistemics.Evidence("observation", "invalid for dreams", 3, "observation:test"),
        )
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM epistemic_revision"), 1)

        contrary_origin = await event(self.c, self.at, "test.observed")
        contrary = await self.memory("contrary", contrary_origin, "The controlled result did not replicate.")
        proof = epistemics.Evidence("observation", "Controlled comparison", 3, f"observation:{contrary_origin}")

        async def observe(conn):
            await knowledge.link(
                conn, earlier, contrary, "CONTRADICTS", contrary_origin, 0.99, self.at, evidence=proof,
            )

        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            async with self.c.transaction():
                await observe(self.c)
                raise RuntimeError("interrupted")
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM epistemic_revision"), 1)
        async with self.pool.acquire() as restarted:
            await restarted.execute("SET search_path TO " + self.schema)
            await observe(restarted)
            await observe(restarted)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM epistemic_revision"), 2)
        later = self.at + timedelta(days=31)
        ordinary = await knowledge.retrieve(self.c, None, None, "training", later)
        reconsider = await knowledge.retrieve(self.c, None, None, "training", later, review=True)
        self.assertNotIn(earlier, {row["id"] for row in ordinary})
        recovered = next(row for row in reconsider if row["id"] == earlier)
        self.assertTrue(recovered["dormant"])
        self.assertEqual(recovered["belief_status"], "contested")
        self.assertAlmostEqual(recovered["confidence"], 0.34)
        self.assertTrue(any(v["relation"] == "CONTRADICTS" for v in recovered["related_evidence"]))
        self.assertNotIn(private, {row["id"] for row in reconsider})

    async def test_busy_day_selects_across_checkpoints_before_summaries(self):
        await migrate(scoped_pool(self.c))
        world = World()
        world.cfg["dream_associations"] = False
        day = self.at.astimezone(world.zone).date()
        start = world.day(day)[0].start
        now = world.day(day + timedelta(days=1))[0].start + timedelta(hours=1)
        significant = {0: "observation", 19: "contradiction", 37: "association"}
        for index in range(40):
            stamp = start + timedelta(minutes=5 * index)
            body = f"Material fixture {index}" if index in significant else f"Routine fixture {index}"
            await self.c.execute(
                """INSERT INTO inbound(id,author,channel,body,at,due,state)
                VALUES($1,'7','9',$2,$3,$3,'done')""",
                str(index), body, stamp,
            )
        run = await schedule(self.c, now, "reflection.run", "epistemic-reflection", {"day": str(day)})

        class ExplicitFixture:
            async def ask(self, instruction, data, **kwargs):
                self_check = "Each candidate has kind" in instruction
                if not self_check:
                    raise AssertionError("The new run should not derive candidates from summaries.")
                candidates = []
                for key, quote in data["record"]:
                    if quote.startswith("Material fixture "):
                        index = int(quote.rsplit(" ", 1)[-1])
                        candidates.append(dict(
                            kind=significant[index], key=key, quote=quote, topic=f"Fixture {index}",
                            fact=quote, confidence=0.7, importance=0.95,
                        ))
                return {"summary": "", "candidates": candidates}

        for _ in range(24):
            job = await self.c.fetchrow("SELECT * FROM event WHERE id=$1", run)
            if await reflection.step(self.c, job, now, world, ExplicitFixture()):
                break
        else:
            self.fail("Reflection did not complete its bounded fixture.")
        rows = await self.c.fetch(
            """SELECT m.fact,m.category,p.record_key,p.passage FROM memory m
            JOIN memory_provenance p ON p.memory_id=m.id ORDER BY m.id""",
        )
        self.assertEqual([row["record_key"] for row in rows], ["in:0", "in:19", "in:37"])
        self.assertTrue(all(row["fact"] == row["passage"] for row in rows))
        self.assertEqual(rows[-1]["category"], "hypothesis")
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM epistemic_evidence"), 0)


    async def test_duplicate_research_passage_stalls_without_false_resolution(self):
        await migrate(scoped_pool(self.c))
        world = World()
        origin = await event(self.c, self.at, "test.question")
        async with self.c.transaction():
            question = await goals.open_question(
                self.c, world, origin, "training", "Does training transfer?",
                "Existing results disagree.", self.at, 0.8,
            )
        for index, (passage, expected) in enumerate((
            ("One study measured improvement.", "candidate_answer"),
            ("One study  measured improvement.", "repeated_passage"),
            (None, "no_grounded_passage"),
        )):
            at = self.at + timedelta(minutes=index + 1)
            key = f"rss:attempt:{index}"
            await store_item(self.c, {
                "key": key, "provider": "rss", "url": f"https://example.test/attempt/{index}",
                "title": f"Attempt {index}", "topic": "training", "metadata": {"body": passage or ""},
            }, at)
            origin = await event(self.c, at, "rss.examined", key)
            async with self.c.transaction():
                outcome = await investigation.record(
                    self.c, question, origin, key, at, passage, None, False, "A new search.", 2,
                )
            self.assertEqual(outcome, expected)
        state = await self.c.fetchrow("SELECT status,next_action FROM research_question WHERE id=$1", question)
        self.assertEqual(tuple(state), ("exhausted", "DEFER"))
        self.assertEqual(await self.c.fetchval("SELECT progress FROM goal WHERE question_id=$1", question), 1)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM research_evidence WHERE role='supports'"), 1)


    async def test_structural_retrieval_adds_a_scoped_analogy_without_a_lexical_match(self):
        await migrate(scoped_pool(self.c))
        origin = await event(self.c, self.at, "test.ecology")
        fact = "Separated stands survived because different pathogens attacked each species."
        memory = await self.memory("trees", origin, fact)
        await epistemics.provenance(self.c, memory, origin, "source:trees", passage=fact)
        await abstraction.save(self.c, memory, origin, {
            "mechanism": "independent_redundancy",
            "mapping": "The susceptible stands correspond to replicated components.",
            "condition": "Different components fail under different stresses.",
            "boundary": "A common stress can remove all components.",
            "implication": "Test diversity against the shared hazard.",
        }, self.at)
        query = "Would adding a backup data center remove the single point of failure?"
        direct = await knowledge.retrieve(self.c, "7", "9", query, self.at)
        self.assertFalse(any(m["match"] for m in direct))
        context = await knowledge.cognitive_recall(self.c, "7", "9", query, self.at, 4, {})
        self.assertEqual(context["structural_analogies"][0]["memory_id"], memory)
        self.assertIn("common stress", context["structural_analogies"][0]["boundary"])
        self.assertEqual(context["structural_analogies"][0]["passage"], fact)
        await self.c.execute("UPDATE memory SET superseded=true WHERE id=$1", memory)
        self.assertEqual(await abstraction.recall(self.c, "7", "9", query, self.at), [])

    async def test_dream_hypothesis_needs_a_test_and_keeps_parent_memories(self):
        await migrate(scoped_pool(self.c))
        world = World()
        world.cfg["dream_associations"] = True
        day = self.at.astimezone(world.zone).date()
        now = world.day(day + timedelta(days=1))[0].start + timedelta(hours=1)
        origin = await event(self.c, self.at, "test.reading")
        a = await self.memory("a", origin, "Repeated encounters increase the cost of misleading a rival.")
        b = await self.memory("b", origin, "Signals let parties choose how much to disclose.", kind="web")
        run = await schedule(self.c, now, "reflection.run", "dream-fixture", {"day": str(day)})

        class Model:
            async def ask(self, instruction, data, **kwargs):
                if "sources" in data:
                    return {
                        "hypothesis": "Repeated encounters make deception less useful even with incomplete disclosure.",
                        "refs": [a, b],
                        "test": "Compare one-shot and repeated encounters with identical reporting costs.",
                        "boundary": "The effect could disappear if parties never observe subsequent outcomes.",
                    }
                return {"summary": "", "candidates": []}

        for _ in range(20):
            job = await self.c.fetchrow("SELECT * FROM event WHERE id=$1", run)
            if await reflection.step(self.c, job, now, world, Model()):
                break
        else:
            self.fail("Dream fixture did not finish.")
        parents = await self.c.fetch(
            """SELECT parent_memory FROM memory_provenance p JOIN memory m ON m.id=p.memory_id
            WHERE m.category='hypothesis' ORDER BY parent_memory""",
        )
        self.assertEqual([row["parent_memory"] for row in parents], [a, b])
        self.assertIn("one-shot and repeated", await self.c.fetchval("SELECT question FROM research_question"))
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM epistemic_evidence"), 0)


class ProspectivePlanning(unittest.TestCase):
    def test_recovery_can_leave_time_for_investigation_without_crossing_a_reservation(self):
        at = datetime(2026, 11, 23, 13, tzinfo=UTC)
        needs = dict(energy=0.34, attention=0.35, load=0.5, curiosity=0.9, rest=0.7, social=0.5)
        opportunity = {"topic": "training", "weight": 0.4, "goal": True}
        window = Slot("review", at, at + timedelta(hours=1), "fixture")
        planned = compare_opportunities(window, at, needs, opportunity, None, None, None)
        self.assertEqual(planned.reason, PLANNED_RECOVERY)
        self.assertEqual(planned.end, at + timedelta(minutes=30))
        recovered = advance_needs(needs, "rest", (planned.end - at).total_seconds())
        later = compare_opportunities(window, planned.end, recovered, opportunity, None, None, None)
        self.assertEqual(later.kind, "read")
        reservation = at + timedelta(minutes=20)
        short_window = Slot("review", at, reservation, "fixture")
        shortened = compare_opportunities(short_window, at, needs, opportunity, None, None, None)
        self.assertEqual(shortened.end, reservation)
        self.assertNotIn("plan", shortened.comparison)
        self.assertEqual(
            compare_opportunities(window, at, needs, None, None, None, None).end, window.end,
        )


class ReadingDepth(unittest.IsolatedAsyncioTestCase):
    async def test_critical_reading_retains_a_later_exact_passage(self):
        class Fixture:
            world = World()

            async def ask(self, instruction, data, **kwargs):
                note = dict(claim="A result with conditions.", evidence="", interpretation="", uncertainty="", question="")
                if "source" in data:
                    note["source_quote"] = data["source"]
                return note

        model = Fixture()
        model.world.cfg["chunk_characters"] = 30
        item = {"title": "A long trial", "metadata": {
            "coverage": "accessible article text",
            "body": "They started the comparison. Only trained tasks improved.",
        }}
        progress = {}
        for _ in range(5):
            if await cognition.comprehension_step(model, item, [], progress, depth="critical") is not None:
                break
        else:
            self.fail("Comprehension did not finish.")
        self.assertIn("Only trained tasks improved.", progress["evidence_passages"])
