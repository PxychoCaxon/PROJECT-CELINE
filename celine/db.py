import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import asyncpg
from .observatory import runtime


def now():
    return datetime.now(UTC)


def log(event, **fields):
    runtime.diagnostic(event, fields.get("error"))
    print(json.dumps({"at": now().isoformat(), "event": event, **fields}, default=str), flush=True)


async def count(c, at, metric):
    await c.execute(
        """INSERT INTO runtime_counter VALUES($1,$2,1) ON CONFLICT(day,metric)
        DO UPDATE SET total=runtime_counter.total+1""",
        at.date(),
        metric,
    )


async def open_pool(url=None):
    dsn = url or os.getenv("DATABASE_URL")
    if url is None:
        deployment = os.getenv("CELINE_DB_DEPLOYMENT")
        mode = os.getenv("CELINE_DB_MODE")
        if deployment and (deployment not in {"bundled", "external"} or mode != deployment):
            raise ValueError("database mode does not match the selected Compose deployment")
        if deployment == "bundled" and dsn:
            raise ValueError("DATABASE_URL requires the external database deployment")
    if not dsn:
        secret = Path("/run/celine-db/password")
        if not secret.is_file():
            raise ValueError("database credential missing; start the bundled database or configure the external deployment")
        kwargs = dict(
            host="postgres",
            database="celine_world",
            user="celine_world",
            password=secret.read_text().strip(),
        )
    else:
        kwargs = dict(dsn=dsn)

    async def setup(c):
        await c.set_type_codec("jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads)

    return await asyncpg.create_pool(
        **kwargs,
        init=setup,
        min_size=1,
        max_size=10,
        timeout=8,
        command_timeout=40,
        server_settings={"timezone": "UTC"},
    )


async def migrate(pool, directory=Path("migrations")):
    async with pool.acquire() as c, c.transaction():
        await c.execute("SELECT pg_advisory_xact_lock(797001)")
        await c.execute(
            "CREATE TABLE IF NOT EXISTS celine_migration(version text PRIMARY KEY, digest text NOT NULL)"
        )
        for path in sorted(directory.glob("*.sql")):
            sql = path.read_text(encoding="utf8")
            digest = hashlib.sha256(sql.encode()).hexdigest()
            previous = await c.fetchval(
                "SELECT digest FROM celine_migration WHERE version=$1", path.name
            )
            if previous and previous != digest:
                raise ValueError("applied migration checksum mismatch")
            if not previous:
                await c.execute(sql)
                await c.execute("INSERT INTO celine_migration VALUES($1,$2)", path.name, digest)
                log("migration", version=path.name)


async def event(c, at, kind, ref=None, *, actor="world", parent_id=None, **data):
    key = await c.fetchval(
        """INSERT INTO event(at,kind,ref,detail,actor,correlation,cause,version)
        VALUES ($1,$2,$3,$4,$5,coalesce((SELECT correlation FROM event WHERE id=$6),$3),$6,
        (SELECT version FROM world WHERE id=1)) RETURNING id""",
        at,
        kind,
        ref,
        data,
        actor,
        parent_id,
    )
    log(kind, ref=ref)
    return key


async def schedule(c, at, kind, key, data, cause=None):
    if kind not in {
        "rss.poll",
        "rss.read",
        "youtube.read",
        "web.read",
        "conversation.summarize",
        "reflection.run",
        "goal.review",
        "experience.interpret",
        "visual.consider",
        "visual.share",
    }:
        raise ValueError("unsupported cognition job")
    return await c.fetchval(
        """INSERT INTO event(at,kind,ref,detail,actor,correlation,cause,
        version,dedup,status,due) VALUES($1,$2,$3,$4,'scheduler',$3,$5,
        (SELECT version FROM world WHERE id=1),$3,'pending',$1)
        ON CONFLICT(dedup) DO NOTHING RETURNING id""",
        at,
        kind,
        key,
        data,
        cause,
    )


async def enqueue(c, key, target, reason, ref, due, expires, body=None):
    await c.execute(
        """INSERT INTO outbox(id,author,channel,guild,reason,ref,due,expires,body)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9) ON CONFLICT DO NOTHING""",
        key,
        target["author"],
        target["channel"],
        target["guild"],
        reason,
        ref,
        due,
        expires,
        body,
    )
