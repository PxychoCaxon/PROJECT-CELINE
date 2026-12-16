import asyncio
import json
import os
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from celine import admin
from celine.observatory import queries, install, runtime, CAT
from celine.observatory.security import Access
from tests.test_pipeline import DatabaseCase, migrate_one

OWNER = "owner-0123456789-0123456789"
VIEW = "view-0123456789-0123456789"
DIAG = "diagnostic-key-01234567890"


class Registry(unittest.TestCase):
    def test_exception_cancellation_and_idle(self):
        with patch.object(runtime, "enabled", True):
            before = list(runtime.history)
            with runtime.observe(797003, 1):
                pass
            self.assertEqual(before, list(runtime.history))
            for exc, expected in (
                (TimeoutError, "failed"),
                (asyncio.CancelledError, "cancelled"),
            ):
                with self.assertRaises(exc), runtime.observe(797003, 1):
                    runtime.stage("context")
                    with runtime.external("model"):
                        self.assertEqual(runtime.active[797003]["status"], "waiting")
                        raise exc
                self.assertFalse(runtime.active)
                self.assertEqual(runtime.history[0]["status"], expected)
            for _ in range(90):
                with runtime.observe(797002, 60):
                    runtime.stage("advance")
            self.assertEqual(len(runtime.history), 80)

    def test_secrets(self):
        with patch.dict(
            os.environ,
            {
                "CELINE_OBSERVATORY_OWNER": OWNER,
                "DATABASE_URL": "postgresql://u:pass%21@host/db",
            },
        ):
            clean = Access().encode(
                {
                    "text": ["pass!", "Bearer xyz", OWNER, "https://site/?pin=1234"],
                    "nested": {"api_key": "leak"},
                }
            )
            for value in ("pass!", "xyz", OWNER, "pin=", "leak"):
                self.assertNotIn(value.encode(), clean)


class Observatory(DatabaseCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.addCleanup(patch.stopall)
        patch.dict(
            os.environ,
            {
                "CELINE_OBSERVATORY_OWNER": OWNER,
                "CELINE_OBSERVATORY_VIEW": VIEW,
                "CELINE_OBSERVATORY_DIAGNOSTICS": DIAG,
            },
        ).start()
        patch.object(runtime, "enabled", False).start()
        app = web.Application(client_max_size=2048)
        self.scoped = SimpleNamespace(acquire=self.acquire)
        bridge = SimpleNamespace(
            is_ready=lambda: False, projection=SimpleNamespace(last=None)
        )
        install(
            app,
            self.scoped,
            self.world,
            {"last_tick": None, "desired": None},
            lambda: bridge,
            None,
            None,
            SimpleNamespace(model=None, used_models={}),
        )
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    @asynccontextmanager
    async def acquire(self, **kwargs):
        yield self.c

    async def post(self, op, data, role=OWNER, status=200, **extra):
        headers = {"Authorization": "Bearer " + role, **extra}
        async with self.client.post("/api/v1/" + op, json=data, headers=headers) as r:
            self.assertEqual(r.status, status, (op, data, await r.text()))
            if status == 200:
                return await r.json()

    async def test_permissions(self):
        await self.post("snapshot", {}, "", 401)
        for key in (VIEW, DIAG):
            await self.post("records", {"table": "memory"}, key, 403)
            await self.post("asset", {"table": "visual_revision", "id": "r"}, key, 403)
            await self.post("ledger", {"table": "daily_usage"}, key, 403)
            await self.post("settings", {}, key, 403)
        await self.post("records", {"table": "daily_usage"}, DIAG)
        await self.post(
            "records", {"table": "memory"}, OWNER, 403, **{"X-Privacy": "1"}
        )
        await self.post("snapshot", {}, OWNER, 403, Origin="https://other.invalid")
        await self.post("records", {"table": "memory; DROP TABLE world"}, status=400)
        await self.post(
            "records", {"table": "memory", "match": {"id OR true": 1}}, status=400
        )
        await self.post("records", {"table": "memory", "q": "x" * 3000}, status=413)
        await self.post("settings", {})
        await self.post("operations", {}, DIAG)
        await self.post("operations", {}, VIEW, 403)
        await self.post("neighbors", {"id": 1, "depth": 4}, status=400)
        await self.post("neighbors", {"id": 1, "depth": 2})
        await self.post("snapshot", {}, VIEW)

    async def test_catalog_and_read_only(self):
        await self.book()
        before = await self.c.fetchval("SELECT to_jsonb(w) FROM world w")
        async with self.c.transaction(readonly=True):
            for name in CAT:
                with self.subTest(table=name):
                    rows = await queries.records(self.c, name, {})
                    await queries.coverage(self.c, name)
                    if rows["rows"]:
                        await queries.records(
                            self.c, name, {"key": rows["rows"][0]["_key"]}
                        )
        await self.post("ledger", {"global": True, "q": "tomorrow"})
        await self.post("snapshot", {})
        self.assertEqual(
            before, await self.c.fetchval("SELECT to_jsonb(w) FROM world w")
        )

    async def test_legacy_and_forget(self):
        msg, _ = await self.receive("legacy fact " + OWNER)
        origin = await self.c.fetchval("SELECT id FROM event ORDER BY id DESC LIMIT 1")
        memory = await self.c.fetchval(
            """INSERT INTO memory(author,channel,topic,fact,source,at,origin,confidence)
            VALUES ('7','9','topic','historical memory',$1,$2,$3,1) RETURNING id""",
            msg["id"],
            self.t,
            origin,
        )
        await self.c.execute(
            """INSERT INTO research_question(question,origin,topic,depth,updated)
            VALUES ('legacy question',$1,'topic',1,$2)""",
            memory,
            self.t,
        )
        await self.c.execute(
            """INSERT INTO visual_artifact(id,origin,visibility,title,category,summary,purpose,created_at,updated_at,status)
            VALUES ('old',$1,'private','prior drawing','test','retained','study',$2,$2,'draft')""",
            origin,
            self.t,
        )
        await self.c.execute(
            """INSERT INTO goal(identity,origin,kind,description,motivation,evidence_refs,priority,created_at,review_at,criteria,author,channel)
            VALUES ('g',$1,'SOCIAL','retained goal','test',ARRAY[$1::bigint],0.5,$2,$2,'{}','7','9')""",
            origin,
            self.t,
        )
        await self.c.execute(
            """INSERT INTO intention(identity,origin,kind,motivation,evidence_refs,payload,priority,created_at,updated_at,earliest_at,expires_at,author,channel)
            VALUES ('i',$1,'ASK_QUESTION','legacy',ARRAY[$1::bigint],'{}',0.5,$2,$2,$2,$2,'7','9')""",
            origin,
            self.t,
        )
        await migrate_one(self.c)
        for name in (
            "memory",
            "research_question",
            "intention",
            "goal",
            "visual_artifact",
        ):
            data = await self.post("records", {"table": name})
            self.assertTrue(data["rows"])
            detail = await self.post(
                "records", {"table": name, "key": data["rows"][0]["_key"]}
            )
            self.assertTrue(detail["links"])
        self.assertNotIn(OWNER, str(await self.post("records", {"table": "inbound"})))
        with patch.object(
            admin, "open_pool", AsyncMock(return_value=self.forget_pool())
        ):
            await admin.run(SimpleNamespace(command="forget", author="7", confirm=True))
        for name in ("inbound", "memory", "research_question", "intention", "goal"):
            self.assertFalse((await self.post("records", {"table": name}))["rows"])
        self.assertFalse(
            (await self.post("ledger", {"global": True, "q": "historical memory"}))[
                "rows"
            ]
        )

    def forget_pool(self):
        case = self

        class Pool:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            acquire = case.acquire

        return Pool()

    async def test_pages_and_stream(self):
        await self.c.execute("""INSERT INTO event(at,kind,detail)
             SELECT now(),'event.'||i,'{}' FROM generate_series(1,60) i""")
        for kind, q in (("records", {"table": "event"}), ("ledger", {})):
            a = await self.post(kind, q)
            b = await self.post(kind, dict(q, cursor=a["cursor"]))
            self.assertEqual(len(a["rows"]), 24)
            self.assertTrue(
                {tuple(r["_key"]) for r in a["rows"]}.isdisjoint(
                    tuple(r["_key"]) for r in b["rows"]
                )
            )
        for _ in range(2):
            async with self.client.get(
                "/api/v1/live", headers={"Authorization": "Bearer " + VIEW}
            ) as r:
                self.assertTrue((await r.content.readline()).startswith(b"id: "))
                self.assertIn(b'"reset": true', await r.content.readline())

    async def test_large_history(self):
        import time

        await self.c.execute("""INSERT INTO event(at,kind,detail)
             SELECT now()-i*interval '1 second','event.'||i,'{}' FROM generate_series(1,100000) i""")
        await self.c.execute("ANALYZE event")
        for op, q in [
            ("snapshot", {}),
            ("ledger", {}),
            ("records", {"table": "event"}),
        ]:
            start = time.monotonic()
            result = await self.post(op, q)
            print("100k events", op, round((time.monotonic() - start) * 1000, 2), "ms")
            self.assertLessEqual(len(result.get("rows", [])), 24)

    async def test_resume_concurrent_and_replay(self):
        headers = {"Authorization": "Bearer " + VIEW}
        with runtime.observe(797002, 60):
            runtime.stage("advance")
        headers["Last-Event-ID"] = f"{runtime.instance}-{runtime.revision}"
        async with self.client.get("/api/v1/live", headers=headers) as r:

            async def message():
                await r.content.readline()
                data = json.loads((await r.content.readline())[6:])
                await r.content.readline()
                return data

            first = await message()
            self.assertFalse(first["reset"])
            self.assertEqual(first["runs"], [])
            with runtime.observe(797003, 1):
                runtime.stage("context")
                with runtime.observe(797005, 2):
                    runtime.stage("lease", job=123)
                    started = asyncio.get_running_loop().time()
                    snapshot = await asyncio.wait_for(message(), 2)
                    print(
                        "Stream update ms",
                        round((asyncio.get_running_loop().time() - started) * 1000, 2),
                    )
                    self.assertEqual(len(snapshot["active"]), 2)
                    self.assertNotIn("job", snapshot["active"][1])
            final = await asyncio.wait_for(message(), 2)
            self.assertEqual(len(final["runs"]), 2)
            self.assertFalse(final["active"])

    async def test_rate_and_config(self):
        self.world.cfg["test_password"] = "private-setting"
        self.assertNotIn("private-setting", str(await self.post("settings", {})))
        for _ in range(20):
            await self.post("session", {}, "wrong", 401)
        await self.post("session", {}, "wrong", 429)
