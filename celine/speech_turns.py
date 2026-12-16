"""Local speech wording and authoritative inbound/outbox handling shared by voice transports."""

import asyncio
from datetime import timedelta
import re
import time

from .db import event, log, now
from .workers import DeliveryError


CACHED_ACKNOWLEDGMENT = "mm."


def segments(text, split_long=True):
    # Never give generated model-control tags to speech synthesis.
    text = " ".join(re.sub(r"\[[^\]]{1,80}\]", "", text).split())
    if not text:
        raise DeliveryError("voice_empty")
    if not split_long or len(text) <= 160:
        return [text]
    clauses = re.split(r"(?<=[.!?])\s+", text)
    chunks, first = [], []
    for clause in clauses:
        first.append(clause)
        if len(" ".join(first)) >= 55 and len(chunks) < 2:
            chunks.append(" ".join(first))
            first = []
    if first:
        chunks.append(" ".join(first))
    return chunks


async def cleanup(pool, ref):
    async with pool.acquire() as c, c.transaction():
        await c.execute(
            "UPDATE inbound SET state='expired' WHERE id=$1 AND state='pending'",
            ref,
        )
        row = await c.fetchrow(
            """UPDATE outbox SET
                state=CASE WHEN state='sending' THEN 'uncertain' ELSE 'expired' END,
                error='voice_turn_ended',evaluated_at=$2 WHERE reason IN ('reply','voice_opening') AND ref=$1
                AND state IN ('pending','sending') RETURNING author,origin""",
            ref,
            now(),
        )
        if row:
            await event(
                c,
                now(),
                "voice.turn.ended",
                ref,
                actor=row["author"],
                parent_id=row["origin"],
            )


async def turn(pool, workers, audio, recognition, ref, *, coordinated=False):
    try:
        began = time.monotonic()
        text = await recognition
        log(
            "voice.recognized",
            ref=ref,
            after_endpoint_ms=round((time.monotonic() - began) * 1000),
        )
        if not text or not any(ch.isalnum() for ch in text):
            return
        at = now()
        author, channel = audio.scope
        message = {
            "id": ref,
            "author": author,
            "channel": channel,
            "guild": None,
            "body": text[:3500],
            "at": at,
        }
        async with pool.acquire() as c:
            if coordinated:
                await c.execute("SELECT pg_advisory_lock(797018)")
            try:
                async with c.transaction():
                    if coordinated and (
                        not audio.allowed(message) or not await audio.active(c)
                    ):
                        return
                    await workers.engine.receive(c, message, at, spoken=True)
                async with asyncio.timeout(65 if coordinated else 25):
                    cognition_started = time.monotonic()
                    while (
                        await c.fetchval("SELECT state FROM inbound WHERE id=$1", ref)
                        == "pending"
                    ):
                        await workers.inbox(c)
                        due = await c.fetchval(
                            "SELECT due FROM inbound WHERE id=$1", ref
                        )
                        if not due or due > now() + timedelta(seconds=10):
                            log("voice.turn.unavailable", ref=ref)
                            return
                        await asyncio.sleep(0.02)
                    log(
                        "voice.cognition",
                        ref=ref,
                        elapsed_ms=round((time.monotonic() - cognition_started) * 1000),
                    )
                    await workers.dispatch(c)
            finally:
                if coordinated:
                    await c.execute("SELECT pg_advisory_unlock(797018)")
    except TimeoutError:
        log("voice.turn.timeout", ref=ref)
    finally:
        await cleanup(pool, ref)


async def reap(task):
    result = (await asyncio.gather(task, return_exceptions=True))[0]
    if isinstance(result, Exception):
        log("voice.turn.failed", error=type(result).__name__)
