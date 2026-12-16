"""Retain seed 17 in a fresh schema on a disposable test server for browser QA."""

import asyncio
import os
from unittest.mock import patch
from tests.behavioral_evaluation import evaluate, CognitivePipeline


async def retain(case):
    await case.pool.release(case.c)
    await case.pool.close()
    print("Test schema", case.schema)


if __name__ == "__main__":
    if (
        os.environ.get("CELINE_TEST_URL")
        != "postgresql://postgres@cel-observe-db/celine_test"
    ):
        raise SystemExit("Only for the isolated observatory browser test database")
    with patch.object(CognitivePipeline, "asyncTearDown", retain):
        asyncio.run(evaluate(17))
