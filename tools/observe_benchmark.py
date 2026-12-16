"""Run with python -m tools.observe_benchmark on CELINE_TEST_URL only."""

import asyncio
import time
import statistics
import os
from contextlib import nullcontext
from types import SimpleNamespace
from tests.test_pipeline import DatabaseCase


async def main():
    case = DatabaseCase()
    await case.asyncSetUp()
    samples = []
    observers = int(os.getenv("OBSERVERS", "-1"))
    clients = []
    tasks = []
    if observers >= 0:
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer
        from celine.observatory import runtime, install
        from celine.db import open_pool

        key = "temporary-benchmark-owner-key"
        os.environ["CELINE_OBSERVATORY_OWNER"] = key
        app = web.Application(client_max_size=2048)
        pool = await open_pool(os.environ["CELINE_TEST_URL"])

        # Route all observed reads into the very same disposable schema.
        class Scoped:
            @staticmethod
            def acquire(**kwargs):
                from contextlib import asynccontextmanager

                @asynccontextmanager
                async def take():
                    async with pool.acquire(**kwargs) as c:
                        await c.execute("SET search_path TO " + case.schema)
                        yield c

                return take()

        bridge = SimpleNamespace(
            is_ready=lambda: False, projection=SimpleNamespace(last=None)
        )
        install(
            app,
            Scoped,
            case.world,
            {"last_tick": None, "desired": None},
            lambda: bridge,
            None,
            None,
            None,
        )
        client = TestClient(TestServer(app), headers={"Authorization": "Bearer " + key})
        await client.start_server()

        async def consume(stream):
            async for line in stream.content:
                if line.startswith(b"data:"):
                    async with client.post("/api/v1/snapshot", json={}) as r:
                        assert r.status == 200
                        await r.read()

        for _ in range(observers):
            stream = await client.get("/api/v1/live")
            assert stream.status == 200
            clients.append(stream)
            tasks.append(asyncio.create_task(consume(stream)))
    try:
        for i in range(110):
            await case.receive("hello")
            start = time.perf_counter()
            with runtime.observe(797003, 1) if observers >= 0 else nullcontext():
                await case.process()
            if i >= 10:
                samples.append((time.perf_counter() - start) * 1000)
        print(
            "Inbox ms",
            statistics.median(samples),
            statistics.quantiles(samples, n=20)[18],
        )
    finally:
        if observers >= 0:
            for task in tasks:
                task.cancel()
            for result in await asyncio.gather(*tasks, return_exceptions=True):
                if not isinstance(result, asyncio.CancelledError):
                    raise RuntimeError(result)
            for stream in clients:
                stream.close()
            await client.close()
            await pool.close()
        await case.asyncTearDown()


asyncio.run(main())
