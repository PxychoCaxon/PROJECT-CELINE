import unittest
from datetime import UTC, datetime, timedelta

from celine import assessment, goals, institution, observation, trial_learning
from celine.db import event
from celine.knowledge import importance, link, remember
from celine.world import Slot, World
from tests import test_pipeline


class AssessmentCausalityTest(unittest.TestCase):
    def test_prediction_and_acquiring_discriminating_evidence(self):
        at = datetime(2026, 12, 5, tzinfo=UTC)
        world = World()
        stimulus, hidden = assessment.problem(world, at, "reasoning", 0.5)
        self.assertEqual((stimulus, hidden), assessment.problem(world, at, "reasoning", 0.5))
        self.assertNotIn("answer", stimulus)
        common = assessment.observe_action("reasoning", stimulus, hidden, "test_rule", {"test": 1}, 1)
        distinct = assessment.observe_action("reasoning", stimulus, hidden, "test_rule", {"test": 4}, 1)
        undecided = assessment.submit("reasoning", stimulus, [common])
        answer = assessment.submit("reasoning", stimulus, [distinct])
        self.assertEqual(assessment.evaluate("reasoning", hidden, undecided, stimulus)["performance"], 0.5)
        self.assertEqual(assessment.evaluate("reasoning", hidden, answer, stimulus)["performance"], 1)
        wrong = {"prediction": answer["prediction"] + 1}
        self.assertEqual(assessment.evaluate("reasoning", hidden, wrong, stimulus)["performance"], 0)
        with self.assertRaises(ValueError):
            assessment.observe_action("reasoning", stimulus, hidden, "test_rule", {"test": 5}, 1)
        with self.assertRaises(ValueError):
            assessment.evaluate("reasoning", hidden, {**answer, "performance": 1}, stimulus)

    def test_attention_strategy_changes_the_available_evidence(self):
        stimulus = {"sequence_length": 6, "distractors": [1]}
        hidden = {"tones": ["low", "high", "low", "high", "high", "high"], "transitions": [1, 2, 3]}
        scores = []
        for strategy in assessment.STRATEGIES["attention"]:
            observation = assessment.observe_action("attention", stimulus, hidden, strategy, {"inspect": True}, 2)
            submission = assessment.submit("attention", stimulus, [observation])
            scores.append(assessment.evaluate("attention", hidden, submission, stimulus)["performance"])
        self.assertEqual(scores, [1 / 3, 1])

    def test_preferences_follow_observed_results_and_capacity_is_binding(self):
        names = assessment.STRATEGIES["attention"]
        history = [{"strategy": names[1], "performance": 1.0}] * 4
        self.assertEqual(trial_learning.rank(names, names[0], history, 0.5), names[1])
        protocol = {"capacity_cost": 2, "comparability_weight": 0.6, "validity_weight": 1.0}
        evidence = {"performance": 0.0, "proposal": True}
        self.assertEqual(institution.rank(institution.OPERATIONS, evidence, protocol, 2)[1], "allocate_trial")
        self.assertEqual(institution.rank(institution.OPERATIONS, evidence, protocol, 1)[1], "retain_protocol")

    def test_short_observation_can_outrank_a_long_unimportant_passage(self):
        weights = World().cfg["importance_weights"]
        evidence = [{"description": "instrument fault", "significance": 1.0, "goal_relevance": 1}]
        self.assertGreater(
            importance("instrument fault", [], weights, evidence),
            importance("plants trees stars lamps clouds chairs books candles doors walls floors rain light shoes bags", [],
                       weights, evidence),
        )


class AssessmentPersistenceTest(test_pipeline.DatabaseCase):
    async def test_new_evidence_reopens_an_exhausted_research_question(self):
        source = await event(self.c, self.t, "test.original_evidence")
        question = "Was the first signal affected by calibration?"
        qid = await goals.open_question(
            self.c, self.world, source, "instrument design", question, "A comparison could help.", self.t, 0.7,
        )
        await self.c.execute("UPDATE research_question SET status='exhausted' WHERE id=$1", qid)
        later = self.t + timedelta(days=1)
        new_evidence = await event(self.c, later, "test.calibration_report")
        reopened = await goals.open_question(
            self.c, self.world, new_evidence, "instrument design", question,
            "A new calibration report arrived.", later, 0.8,
        )
        self.assertEqual(reopened, qid)
        self.assertEqual(await self.c.fetchval("SELECT status FROM research_question WHERE id=$1", qid), "open")
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM research_evidence WHERE question_id=$1", qid), 2)

    async def interrupt_practice(self, conversation_minutes):
        start = self.t + timedelta(seconds=1)
        end = start + timedelta(minutes=10)
        self.world.routine = lambda at: (
            Slot("exercise", start, end, "planned exercise") if at < end
            else Slot("meal", end, end + timedelta(hours=1), "meal")
        )
        self.t = start
        practice = await self.tick()
        self.t += timedelta(minutes=1)
        conversation_end = self.t + timedelta(minutes=conversation_minutes)
        await self.c.execute("UPDATE world SET chat_until=$1", conversation_end)
        self.assertEqual((await self.tick())["kind"], "talk")
        self.assertEqual(await self.c.fetchval("SELECT paused_until FROM world"), end)
        self.t = conversation_end
        current = await self.tick()
        self.assertIsNone(await self.c.fetchval("SELECT paused_activity FROM world"))
        return practice, current

    async def test_practice_resumes_before_original_deadline(self):
        prior, current = await self.interrupt_practice(4)
        self.assertEqual(current["kind"], "exercise")
        self.assertEqual(current["ends"], prior["ends"])

    async def test_practice_does_not_resume_after_original_deadline(self):
        _, current = await self.interrupt_practice(11)
        self.assertEqual(current["kind"], "meal")

    async def test_actor_belief_revises_only_after_receiving_its_own_evidence(self):
        topic = "the first instrument was reliable"
        cause = await event(self.c, self.t, "test.instrument_review")
        await observation.publish(self.c, institution.SCIENTIST, cause, "protocol", "finding",
                                  self.t, {"reliable": False})
        with self.assertRaises(ValueError):
            await observation.revise(self.c, "celine", topic, self.t, cause, 0)
        await observation.revise(self.c, institution.SCIENTIST, topic, self.t, cause, 0)
        later = self.t + timedelta(hours=1)
        notice = await event(self.c, self.t, "test.instrument_notice", parent_id=cause)
        await observation.publish(self.c, "celine", notice, "protocol", "finding", self.t,
                                  {"reliable": False}, available_at=later)
        with self.assertRaises(ValueError):
            await observation.revise(self.c, "celine", topic, self.t, notice, 0)
        await observation.revise(self.c, "celine", topic, later, notice, 0)
        self.assertEqual(await observation.belief(self.c, "celine", topic, self.t), 0.5)
        self.assertAlmostEqual(await observation.belief(self.c, "celine", topic, later), 0.44)

    async def test_dependent_sources_do_not_accumulate_confirmation(self):
        source = await event(self.c, self.t, "test.observed")
        conclusion = await remember(self.c, key="conclusion", kind="opinion", origin=source,
                                    at=self.t, topic="instrument", fact="the first measurement was reliable",
                                    confidence=0.6, importance=0.6)
        for index in range(2):
            evidence = await remember(self.c, key=f"retelling-{index}", kind="opinion", origin=source,
                                      at=self.t, topic=f"retelling {index}", fact="another retelling",
                                      confidence=0.7, importance=0.7)
            await link(self.c, conclusion, evidence, "SUPPORTS", source, 1.0, self.t)
        self.assertAlmostEqual(await self.c.fetchval("SELECT confidence FROM memory WHERE id=$1", conclusion),
                               0.6, places=5)
        self.assertEqual(await self.c.fetchval(
            """SELECT count(*) FROM epistemic_evidence e JOIN memory m ON m.proposition_id=e.proposition_id
            WHERE m.id=$1 AND e.kind='derived' AND e.weight=0""", conclusion,
        ), 2)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM epistemic_revision"), 0)

    async def test_decision_boundary_projection_and_recovery(self):
        tomorrow = self.t.astimezone(self.world.zone).date() + timedelta(days=1)
        slot = next(slot for slot in self.world.day(tomorrow) if slot.kind == "session")
        self.t = slot.start
        activity = await self.tick()
        key = str(activity["id"])
        self.assertEqual(activity["kind"], "session")
        visible = await assessment.view(self.c, "celine", key, self.t)
        self.assertEqual([o["kind"] for o in visible], ["stimulus"])
        self.assertNotIn("answer", visible[0]["content"])
        self.assertEqual(await assessment.view(self.c, "operations_reviewer", key, self.t), [])
        self.assertEqual(await assessment.view(self.c, "celine", key, self.t - timedelta(seconds=1)), [])
        self.t = slot.start + (slot.end - slot.start) / 2
        await self.tick()
        self.assertEqual(await self.c.fetchval("SELECT status FROM assessment_episode WHERE activity_id=$1",
                                               activity["id"]), "submitted")
        self.assertNotIn("feedback", [o["kind"] for o in await assessment.view(self.c, "celine", key, self.t)])
        self.e = type(self.e)(self.world, "test-card")
        self.t = slot.end
        await self.tick()
        await self.tick()
        self.assertEqual(await self.c.fetchval("SELECT status FROM assessment_episode WHERE activity_id=$1",
                                               activity["id"]), "consolidated")
        self.assertEqual(await self.c.fetchval(
            """SELECT count(*) FROM world_observation WHERE observer='celine' AND subject=$1 AND kind='feedback'""",
            key), 1)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM institutional_review WHERE assessment=$1",
                                               activity["id"]), 2)
