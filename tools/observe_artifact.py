"""Populate only a retained test schema from observe_history.py using the renderer test."""

import asyncio
import os
import re

from celine.db import open_pool, now
from celine.world import World
from tests.test_visual import VisualPipeline


async def main():
    schema = os.environ["TEST_SCHEMA"]
    if not re.fullmatch(r"trial_[0-9a-f]{32}", schema):
        raise ValueError("Expected a disposable evaluation schema")
    pool = await open_pool("postgresql://postgres@cel-observe-db/celine_test")
    async with pool, pool.acquire() as c:
        await c.execute("SET search_path TO " + schema)
        if await c.fetchval("select current_schema()") != schema:
            raise ValueError("Missing test schema")
        case = VisualPipeline("test_database_to_actual_renderer_and_back")
        case.c, case.t, case.world = c, now(), World()
        case.world.cfg["visual_enabled"] = True
        case.target = {"author": "7", "channel": "9", "guild": None}
        await case.test_database_to_actual_renderer_and_back()


if __name__ == "__main__":
    asyncio.run(main())
