"""Two application containers, one disposable database. Terminate after durable checkpoints."""

import asyncio
import os
import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from celine import reflection, voice_calls
from celine.db import event, migrate, open_pool, schedule
from celine.engine import Engine
from celine.experience import Experience, store_item
from celine.memory import context
from celine.workers import Workers
from celine.world import World
from tests.test_cognition import FixtureModel, article
from tests.test_pipeline import Transport

BASE = datetime(2026, 11, 23, 13, tzinfo=UTC)
VOICE = voice_calls.VoiceSettings(345, 678, 0, "int8_float16", 16, 300, 60, 0.02)
VOICE_REF = "voice:restart-fixture:utterance"


async def run(phase):
    pool = await open_pool(os.environ["CELINE_TEST_URL"])
    if await pool.fetchval("SELECT current_database()") != "celine_test":
        raise RuntimeError("restart fixture requires the isolated test database")
    await migrate(pool)
    world = World()
    world.cfg.update(interruption_chance=0, personal_checkins=False, rss_sessions=0)
    engine = Engine(world, "restart-fixture")
    clock = BASE
    model = FixtureModel(world)
    worker = Workers(pool, engine, model, Transport(), lambda: clock)
    exp = Experience(world, model, SimpleNamespace(), lambda: clock)
    async with pool.acquire() as c:
        if phase == "prepare":
            async with c.transaction():
                await engine.advance(c, clock)
                await engine.receive(
                    c,
                    dict(
                        id="601",
                        author="7",
                        channel="9",
                        guild=None,
                        at=clock,
                        body="let's talk tomorrow at 8 pm. i like pottery",
                    ),
                    clock,
                )
            model.action = dict(
                action="book", kind="conversation", time="tomorrow 8 pm", minutes=30
            )
            model.facts = [("pottery", "i like pottery", 0.99)]
            clock += timedelta(seconds=8)
            await worker.inbox(c)
            await worker.outbox(c)
            # At night, extract the first segment, then leave the job at its committed cursor.
            clock = datetime(2026, 11, 23, 19, 15, tzinfo=UTC)
            async with c.transaction():
                await engine.advance(c, clock)
            run = await c.fetchrow("SELECT * FROM event WHERE kind='reflection.run'")
            await reflection.step(c, run, clock, world, model)
            assert await c.fetchval("SELECT count(*) FROM reflection_segment") > 0
            # Next day: work on a multi-part reading, then interrupt it with a direct turn.
            clock = next(
                s.start
                for s in world.day(clock.astimezone(world.zone).date())
                if s.kind == "read" and s.start > clock
            ) + timedelta(seconds=1)
            async with c.transaction():
                await engine.advance(c, clock)
                item = article()
                item["metadata"]["body"] = (
                    "A repeated game can sustain cooperation. " * 180
                )
                await store_item(c, item, clock)
                job = await schedule(c, clock, "rss.read", "restart-reading", {})
            for _ in range(2):
                await exp.read(
                    c, await c.fetchrow("SELECT * FROM event WHERE id=$1", job), clock
                )
            assert (await c.fetchval("SELECT checkpoint FROM event WHERE id=$1", job))[
                "progress"
            ]["cursor"] == 1
            async with c.transaction():
                await engine.receive(
                    c,
                    dict(
                        id="602",
                        author="7",
                        channel="9",
                        guild=None,
                        at=clock,
                        body="are we still meeting?",
                    ),
                    clock,
                )
                await c.execute(
                    "UPDATE event SET status='leased',due=$2 WHERE id=$1",
                    job,
                    clock + timedelta(minutes=3),
                )
            assert (
                await c.fetchval("SELECT kind FROM activity WHERE status='active'")
                == "read"
            )
            pottery = await c.fetchval("SELECT id FROM memory WHERE topic='pottery'")
            model.action = {
                "action": "none",
                "social": "REPLY",
                "cognition": {
                    "interpretation": "The participant wants to check the reservation.",
                    "motivation": "Keep the shared plan clear.",
                    "purpose": "Answer using the persisted reservation.",
                    "points": ["Address whether the plan still stands."],
                    "memory_ids": [pottery],
                },
            }
            model.facts = []
            clock += timedelta(seconds=8)
            await worker.inbox(c)
            model.action = {"action": "none", "social": "ACKNOWLEDGE"}
            model.facts = [("mugs", "i collect cobalt mugs", 0.99)]
            spoken = {
                "id": VOICE_REF, "author": "7", "channel": "9", "guild": None,
                "at": clock, "body": "i collect cobalt mugs",
            }
            async with c.transaction():
                origin = await event(c, clock, "fixture.voice", actor="7")
                call = await voice_calls.create(c, VOICE, spoken, origin, {}, clock)
                await voice_calls.transition(c, call, "connected", "fixture", clock)
                await engine.receive(c, spoken, clock, spoken=True)
            audio_worker = Workers(pool, engine, model, Transport(), lambda: clock, voice_session="restart-fixture")
            await audio_worker.inbox(c)
            await c.execute("UPDATE outbox SET state='sending' WHERE ref=$1", VOICE_REF)
            # Stop between a committed decision and delivery, with the reading lease still live.
            os._exit(0)

        clock = await c.fetchval("SELECT cursor_at FROM world")
        async with c.transaction():
            await voice_calls.recover(c, VOICE, clock)
        assert await c.fetchval("SELECT state FROM outbox WHERE ref=$1", VOICE_REF) == "uncertain"
        assert await c.fetchval("SELECT detail FROM voice_call") == "application_restarted"
        recalled = await context(c, world, {"author": "7", "channel": "9", "body": "cobalt mugs?"}, clock)
        assert "i collect cobalt mugs" in {row["fact"] for row in recalled["reported_facts"]}
        assert (
            await c.fetchval("SELECT kind FROM activity WHERE status='active'")
            == "talk"
        )
        assert await c.fetchval("SELECT state FROM inbound WHERE id='602'") == "done"
        assert await c.fetchval("SELECT state FROM outbox WHERE ref='602'") == "pending"
        assert (
            await c.fetchval("SELECT status FROM commitment WHERE id='601'")
            == "confirmed"
        )
        assert (
            await c.fetchval("SELECT count(*) FROM memory WHERE topic='pottery'") == 1
        )
        await worker.outbox(c)
        decision = model.generated[-1][1]["communicative_decision"]
        assert decision["purpose"] == "Answer using the persisted reservation."
        assert decision["evidence"][0]["fact"] == "i like pottery"
        clock += timedelta(minutes=8)
        async with c.transaction():
            await engine.advance(c, clock)
        # The replacement worker claims the expired lease using only persisted progress.
        for _ in range(24):
            await exp.work(c)
            if (
                await c.fetchval(
                    "SELECT status FROM event WHERE dedup='restart-reading'"
                )
                == "done"
            ):
                break
        assert (
            await c.fetchval("SELECT count(*) FROM event WHERE kind='rss.examined'")
            == 1
        )
        next_sleep = next(
            s
            for s in world.day(clock.astimezone(world.zone).date() + timedelta(days=1))
            if s.kind == "sleep"
        )
        clock = next_sleep.start + timedelta(minutes=1)
        async with c.transaction():
            await engine.advance(c, clock)
        old_run = await c.fetchval(
            "SELECT min(id) FROM event WHERE kind='reflection.run'"
        )
        for _ in range(200):
            await exp.work(c)
            if (
                await c.fetchval("SELECT status FROM event WHERE id=$1", old_run)
                == "done"
            ):
                break
        assert (
            await c.fetchval(
                "SELECT count(*) FROM event WHERE kind='memory.consolidation.completed' AND cause=$1",
                old_run,
            )
            == 1
        )
        assert (
            await c.fetchval(
                "SELECT count(*) FROM outbox WHERE reason='reply' AND state='sent'"
            )
            == 2
        )
        assert await c.fetchval("SELECT count(*) FROM commitment") == 1
        assert (
            await c.fetchval("SELECT count(*) FROM activity WHERE status='active'") == 1
        )
    await pool.close()
    print(
        "Replacement container recovered the conversation, voice memory, reading, reservation, and reflection."
    )


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1]))
