import os
import unittest
import uuid
from datetime import UTC, datetime, timedelta

from celine.db import migrate, open_pool
from celine.engine import Engine
from celine.memory import context
from celine.workers import Workers
from celine.world import DAY, MINUTE, World


class Model:
    def __init__(self):
        self.down = False
        self.action = {"action": "none"}
        self.facts = []
        self.generated = []

    async def interpret(self, data, msg):
        if self.down:
            raise TimeoutError()
        return self.action, self.facts

    async def render(self, data, reason):
        if self.down:
            raise TimeoutError()
        self.generated.append((reason, data))
        return "the interface check ran over. another time?" if reason == "explanation" else "here."


class Transport:
    def __init__(self):
        self.messages = {}
        self.drop_ack = False

    def allowed(self, row):
        return row["author"] == "7" and row["channel"] == "9"

    async def deliver(self, row, body, nonce):
        self.messages.setdefault(nonce, (row["reason"], body))
        if self.drop_ack:
            self.drop_ack = False
            raise TimeoutError()
        return nonce


@unittest.skipUnless(os.getenv("CELINE_TEST_URL"), "requires isolated celine_test database")
class DatabaseCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        url = os.environ["CELINE_TEST_URL"]
        self.pool = await open_pool(url)
        self.assertEqual(await self.pool.fetchval("SELECT current_database()"), "celine_test")
        self.schema = "trial_" + uuid.uuid4().hex
        await self.pool.execute("CREATE SCHEMA " + self.schema)
        self.c = await self.pool.acquire()
        await self.c.execute("SET search_path TO " + self.schema)
        await migrate_one(self.c)
        self.t = datetime(2026, 11, 23, 13, tzinfo=UTC)
        self.world = World()
        self.world.cfg["interruption_chance"] = 0
        self.e = Engine(self.world, "test-card")
        self.model, self.transport = Model(), Transport()
        self.worker = Workers(self.pool, self.e, self.model, self.transport, lambda: self.t)
        self.seq = 100
        await self.tick()

    async def asyncTearDown(self):
        await self.pool.release(self.c)
        await self.pool.execute("DROP SCHEMA " + self.schema + " CASCADE")
        await self.pool.close()

    async def tick(self):
        async with self.c.transaction():
            return await self.e.advance(self.c, self.t)

    async def receive(self, body="let's talk tomorrow at 8 pm", mid=None):
        self.seq += 1
        msg = {
            "id": mid or str(self.seq),
            "author": "7",
            "channel": "9",
            "guild": None,
            "body": body,
            "at": self.t,
        }
        async with self.c.transaction():
            inserted = await self.e.receive(self.c, msg, self.t)
        return msg, inserted

    async def process(self):
        self.t += timedelta(seconds=7)
        await self.worker.inbox(self.c)

    async def book(self):
        msg, _ = await self.receive()
        self.model.action = {
            "action": "book",
            "time": "tomorrow 8 pm",
            "minutes": 30,
            "kind": "conversation",
        }
        await self.process()
        await self.worker.outbox(self.c)
        self.model.action = {"action": "none"}
        return await self.c.fetchrow("SELECT * FROM commitment WHERE id=$1", msg["id"])


class Pipeline(DatabaseCase):
    async def test_day_and_restart_catchup(self):
        begin = self.t
        self.t += DAY
        await self.tick()
        # A new engine and database connection use only persisted state.
        await self.pool.release(self.c)
        self.c = await self.pool.acquire()
        await self.c.execute("SET search_path TO " + self.schema)
        self.e = Engine(self.world, "test-card")
        n = await self.c.fetchval("SELECT count(*) FROM event")
        await self.tick()
        self.assertEqual(n, await self.c.fetchval("SELECT count(*) FROM event"))
        rows = await self.c.fetch("SELECT * FROM activity ORDER BY id")
        self.assertEqual(rows[0]["starts"], begin)
        self.assertTrue(all(a["ends"] == b["starts"] for a, b in zip(rows, rows[1:])))
        self.assertIn("session", [r["kind"] for r in rows])
        self.assertEqual(rows[-1]["kind"], self.world.routine(self.t).kind)

    async def test_booking_execution_followthrough_and_memory(self):
        row = await self.book()
        self.assertEqual(row["status"], "confirmed")
        self.assertEqual(row["starts"], datetime(2026, 11, 24, 14, 30, tzinfo=UTC))
        self.t = row["starts"] - MINUTE
        self.assertEqual((await self.tick())["ends"], row["starts"])
        self.t += MINUTE
        self.assertEqual((await self.tick())["kind"], "waiting")
        await self.tick()
        self.assertEqual(
            await self.c.fetchval("SELECT count(*) FROM outbox WHERE reason='arrival'"), 1
        )
        await self.worker.outbox(self.c)
        await self.receive("i prefer green tea")
        self.model.facts = [("tea", "i prefer green tea", 0.99)]
        await self.process()
        await self.worker.outbox(self.c)
        self.assertEqual((await self.tick())["kind"], "talk")
        self.t = row["ends"]
        self.assertNotIn((await self.tick())["kind"], ("waiting", "talk"))
        self.assertEqual(await self.c.fetchval("SELECT status FROM commitment"), "fulfilled")
        self.t += DAY
        await self.tick()
        snapshot = await context(
            self.c, World(), {"author": "7", "channel": "9", "body": "tea?"}, self.t
        )
        self.assertEqual(snapshot["reported_facts"][0]["fact"], "i prefer green tea")
        self.assertEqual(snapshot["calendar"][0]["status"], "fulfilled")
        self.assertIn("waiting", [a[0] for a in snapshot["world_history"]])

    async def test_forced_incident_and_explanation(self):
        self.world.cfg["interruption_chance"] = 1
        row = await self.book()
        self.t = row["starts"]
        self.assertEqual((await self.tick())["kind"], "check")
        incident = await self.c.fetchrow("SELECT * FROM incident")
        self.assertEqual(await self.c.fetchval("SELECT status FROM commitment"), "missed")
        self.t = incident["ends"]
        await self.tick()
        await self.worker.outbox(self.c)
        why, snapshot = self.model.generated[-1]
        self.assertEqual(why, "explanation")
        self.assertEqual(snapshot["calendar"][0]["cause"], incident["cause"])
        self.assertEqual(
            await self.c.fetchval("SELECT count(*) FROM outbox WHERE reason='arrival'"), 0
        )

    async def test_outage_expiry_and_recovery(self):
        row = await self.book()
        self.t = row["starts"]
        await self.tick()
        self.model.down = True
        await self.worker.outbox(self.c)
        self.assertEqual(
            await self.c.fetchval("SELECT attempts FROM outbox WHERE reason='arrival'"), 1
        )
        self.t = row["ends"] + MINUTE
        await self.tick()
        await self.worker.outbox(self.c)
        self.assertEqual(
            await self.c.fetchval("SELECT state FROM outbox WHERE reason='arrival'"), "expired"
        )
        self.assertEqual(await self.c.fetchval("SELECT status FROM commitment"), "missed")
        self.model.down = False
        await self.receive("are you around?")
        await self.process()
        await self.worker.outbox(self.c)
        self.assertIn(("reply", "here."), self.transport.messages.values())

    async def test_duplicates_conflicts_and_reschedule(self):
        row = await self.book()
        _, inserted = await self.receive(mid=row["id"])
        self.assertFalse(inserted)
        msg, _ = await self.receive()
        self.model.action = {
            "action": "book",
            "time": "tomorrow 8 pm",
            "minutes": 30,
            "kind": "conversation",
        }
        await self.process()
        self.assertIn(
            "occupied", await self.c.fetchval("SELECT result FROM inbound WHERE id=$1", msg["id"])
        )
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM commitment"), 1)
        await self.receive("move it to nine pm")
        self.model.action.update(action="reschedule", target=row["id"], time="tomorrow 9 pm")
        await self.process()
        self.assertEqual(
            await self.c.fetchval("SELECT status FROM commitment WHERE id=$1", row["id"]),
            "rescheduled",
        )
        self.assertEqual(
            await self.c.fetchval("SELECT count(*) FROM commitment WHERE status='confirmed'"), 1
        )

    async def test_crash_after_discord_acceptance(self):
        await self.receive("hello")
        await self.process()
        self.transport.drop_ack = True
        await self.worker.outbox(self.c)
        self.assertEqual(await self.c.fetchval("SELECT state FROM outbox"), "sending")
        self.t += MINUTE
        await self.tick()
        await self.worker.outbox(self.c)
        self.assertEqual(await self.c.fetchval("SELECT state FROM outbox"), "sent")
        self.assertEqual(len(self.transport.messages), 1)

    async def test_missing_user_and_quiet_contact(self):
        row = await self.book()
        await self.c.execute("INSERT INTO preference VALUES('7',19,21,true)")
        self.t = row["starts"]
        await self.tick()
        await self.worker.outbox(self.c)
        self.assertFalse(self.model.generated)
        self.t = row["ends"]
        await self.tick()
        await self.worker.outbox(self.c)
        self.assertEqual(await self.c.fetchval("SELECT status FROM commitment"), "missed")

    async def test_participant_arrival_during_outage_is_not_fulfillment(self):
        row = await self.book()
        self.t = row["starts"]
        await self.tick()
        await self.receive("i'm here")
        self.model.down = True
        await self.worker.outbox(self.c)
        self.t = row["ends"]
        await self.tick()
        final = await self.c.fetchrow("SELECT * FROM commitment WHERE id=$1", row["id"])
        self.assertTrue(final["attended"])
        self.assertEqual(final["status"], "missed")
        self.assertIn("delivery", final["cause"])

    async def test_cancel_releases_window_and_corrections_keep_provenance(self):
        row = await self.book()
        await self.receive("cancel tomorrow. i prefer green tea.")
        self.model.action = {"action": "cancel", "target": row["id"]}
        self.model.facts = [("tea", "i prefer green tea", 0.99)]
        await self.process()
        self.assertEqual(await self.c.fetchval("SELECT status FROM commitment"), "cancelled")
        await self.receive("actually i prefer black tea")
        self.model.action = {"action": "none"}
        self.model.facts = [("tea", "i prefer black tea", 0.99)]
        await self.process()
        facts = await self.c.fetch("SELECT source,superseded FROM memory ORDER BY id")
        self.assertEqual([r["superseded"] for r in facts], [True, False])
        self.assertNotEqual(facts[0]["source"], facts[1]["source"])
        self.t = row["starts"]
        self.assertNotEqual((await self.tick())["kind"], "waiting")

    async def test_contextual_study_outreach_has_a_cause_and_cooldown(self):
        self.world.cfg["study_outreach_chance"] = 1
        await self.receive("i am curious about the studies")
        self.model.facts = [("study interest", "i am curious about the studies", 0.99)]
        await self.process()
        await self.worker.outbox(self.c)
        self.t = datetime(2026, 11, 24, 5, 30, tzinfo=UTC)
        await self.tick()
        await self.worker.outbox(self.c)
        reason, ctx = self.model.generated[-1]
        self.assertEqual(reason, "study")
        self.assertEqual(ctx["reason_detail"]["completed_assessment"]["status"], "completed")
        self.t += DAY
        await self.tick()
        self.assertEqual(
            await self.c.fetchval("SELECT count(*) FROM outbox WHERE reason='study'"), 1
        )

    async def test_malformed_wording_delivers_clarification(self):
        from unittest.mock import AsyncMock

        await self.receive("hello")
        await self.process()
        self.model.render = AsyncMock(side_effect=ValueError("malformed"))
        await self.worker.outbox(self.c)
        self.t += MINUTE
        await self.worker.outbox(self.c)
        row = await self.c.fetchrow("SELECT * FROM outbox")
        self.assertEqual(row["state"], "sent")
        self.assertIn("rephrase", row["body"])
        self.assertEqual(len(self.transport.messages), 1)

    async def test_voluntary_checkin_and_topic_history(self):
        from celine.checkins import consider

        await self.receive("i am working on a pottery project")
        self.model.facts = [("pottery project", "i am working on a pottery project", 0.99)]
        await self.process()
        await self.worker.outbox(self.c)
        self.world.cfg.update(checkin_chance=1, checkin_threshold=0)
        self.t += DAY
        # Select a reproducible day on which the optional outreach passes its draw.
        while (
            self.world.rng(f"checkin:7:{self.t.astimezone(self.world.zone).date()}").random() >= 0.6
        ):
            self.t += DAY
        await self.c.execute("INSERT INTO preference VALUES('7',0,0,false)")
        await consider(self.c, self.world, self.t)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM checkin"), 0)
        await self.c.execute("UPDATE preference SET outreach=true WHERE author='7'")
        async with self.c.transaction():
            await consider(self.c, self.world, self.t)
            await consider(self.c, self.world, self.t)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM checkin"), 1)
        await self.c.execute("UPDATE outbox SET state='expired' WHERE reason='checkin'")
        self.t += 5 * DAY
        await consider(self.c, self.world, self.t)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM checkin"), 1)

    async def test_gateway_message_to_delivery(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch

        import discord

        from celine.bridge import Bridge

        msg = SimpleNamespace(
            id=980,
            content="talk tomorrow at 8 pm",
            created_at=self.t,
            guild=None,
            channel=MagicMock(spec=discord.DMChannel),
            author=SimpleNamespace(id=7, bot=False),
        )
        msg.channel.id = 9
        with (
            patch.dict(os.environ, {"CELINE_ALLOWED_USER_ID": "7"}, clear=True),
            patch("celine.bridge.now", lambda: self.t),
        ):
            bridge = Bridge(scoped_pool(self.c), self.e, None)
            await bridge.on_message(msg)
            await bridge.on_message(msg)
            await bridge.close()
        self.model.action = {
            "action": "book",
            "kind": "conversation",
            "time": "tomorrow 8 pm",
            "minutes": 30,
        }
        await self.process()
        await self.worker.outbox(self.c)
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM inbound"), 1)
        self.assertEqual(await self.c.fetchval("SELECT status FROM commitment"), "confirmed")
        self.assertEqual(await self.c.fetchval("SELECT state FROM outbox"), "sent")


def scoped_pool(c):
    # Exercise the production migrator with this test's schema-scoped connection.
    from contextlib import asynccontextmanager

    class ConnectionPool:
        @asynccontextmanager
        async def acquire(self):
            yield c

    return ConnectionPool()


async def migrate_one(c):
    await migrate(scoped_pool(c))
    await migrate(scoped_pool(c))
