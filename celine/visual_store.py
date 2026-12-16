"""Authoritative drawing identity, revision history, and render execution."""

import asyncio
import base64
import binascii
import hashlib
import json
import os
import struct
import uuid
from datetime import timedelta

import aiohttp

from . import mental_state
from .db import count, event, now, schedule

STORE_LOCK = 797015
RUNNER_LOCK = 797014
MAX_SPEC_BYTES = 480_000
MAX_REPLY_BYTES = 7_000_000


def enabled(cfg):
    return cfg.get("visual_enabled", False)


async def render_budget_exhausted(c, world, at):
    used = await c.fetchval(
        "SELECT total FROM runtime_counter WHERE day=$1 AND metric='visual.render'",
        at.astimezone(world.zone).date(),
    )
    return (used or 0) >= world.cfg["visual_daily_renders"]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode()


def composition_parts(spec):
    return [
        *[row["id"] for row in spec.get("nodes", ())],
        *[edge["from"] + ":" + edge["to"] for edge in spec.get("edges", ())],
        *[row["id"] for row in spec.get("primitives", ())],
        *[f"measurement:{index}" for index, _ in enumerate(spec.get("values", ()), 1)],
    ]


async def queue(
    c, cfg, *, origin, at, specification, purpose, summary, reason, evidence,
    target=None, previous=None, experience=None, goal=None, question=None,
    uncertainty=(), effort=0, slot="drawing",
):
    """Caller owns the transaction. A working revision never replaces the current one."""
    raw = encoded(specification)
    if len(raw) > min(MAX_SPEC_BYTES, cfg["visual_artifact_bytes"]):
        return None
    await c.execute("SELECT pg_advisory_xact_lock($1)", STORE_LOCK)
    key = digest(f"{origin}:{slot}".encode())[:32]
    if await c.fetchval("SELECT id FROM visual_render_job WHERE id=$1", key):
        return key
    author, channel, guild = (target[k] for k in ("author", "channel", "guild")) if target else (None, None, None)
    existing = None
    if previous:
        existing = await c.fetchrow(
            """SELECT a.*,r.specification FROM visual_artifact a JOIN visual_revision r
            ON r.id=a.current_revision WHERE a.current_revision=$1 AND
            (a.author,a.channel,a.guild) IS NOT DISTINCT FROM ($2::text,$3::text,$4::text)
            FOR UPDATE OF a""", previous, author, channel, guild,
        )
        if not existing or existing["specification"] == specification or await c.fetchval(
            """SELECT EXISTS(SELECT FROM visual_render_job WHERE artifact_id=$1
            AND state IN ('draft','pending','rendering','retry'))""", existing["id"],
        ):
            return None
    occupied = await storage(c, existing["id"] if existing else None)
    if occupied["total"] + len(raw) > cfg["visual_storage_bytes"] or (
        occupied["artifact"] + len(raw) > cfg["visual_artifact_bytes"]
    ):
        return None
    sources = dict(evidence)
    sources.setdefault(origin, "origin")
    if previous:
        for old in await c.fetch("SELECT origin,role FROM visual_evidence WHERE revision_id=$1", previous):
            sources.setdefault(old["origin"], old["role"])
    valid = await c.fetchval(
        "SELECT count(*) FROM event WHERE id=ANY($1::bigint[]) AND actor=ANY($2::text[])",
        list(sources), ["world", "self", "scheduler", *([author] if author else [])],
    )
    if valid != len(sources):
        return None
    artifact = existing["id"] if existing else key
    if existing is None:
        await c.execute(
            """INSERT INTO visual_artifact(id,origin,experience_id,goal_id,question_id,author,channel,guild,
            visibility,title,category,summary,purpose,created_at,updated_at,status)
            VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$14,$15)""",
            artifact, origin, experience, goal, question, author, channel, guild,
            "participant" if target else "private", specification["title"],
            specification["type"], summary, purpose, at, "draft" if effort else "pending",
        )
    number = await c.fetchval("SELECT coalesce(max(number),0)+1 FROM visual_revision WHERE artifact_id=$1", artifact)
    await c.execute(
        """INSERT INTO visual_revision(id,artifact_id,previous_id,number,origin,created_at,reason,
        specification,uncertainty,summary,purpose) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)""",
        key, artifact, previous, number, origin, at, reason, specification, list(uncertainty), summary, purpose,
    )
    await c.executemany(
        "INSERT INTO visual_evidence VALUES($1,$2,$3)",
        [(key, source, role) for source, role in sources.items()],
    )
    await c.execute(
        """INSERT INTO visual_render_job(id,artifact_id,revision_id,state,remaining_seconds,next_at,expires_at,checkpoint)
        VALUES($1,$2,$1,$3,$4,$5,$6,$7)""",
        key, artifact, "draft" if effort else "pending", effort, at,
        at + timedelta(days=2) if effort else at + timedelta(minutes=35),
        {"planned_seconds": effort, "completed": [], "remaining": composition_parts(specification)} if effort else {},
    )
    await event(
        c, at, "visual.objective", key, actor=author or "world", parent_id=origin,
        artifact=artifact, revision=number, effort_seconds=effort,
    )
    return key


async def storage(c, artifact=None):
    return await c.fetchrow(
        """WITH sizes AS (SELECT artifact_id,octet_length(specification::text)::bigint
        + coalesce(octet_length(scene::text),0) + coalesce(octet_length(preview),0) AS bytes FROM visual_revision)
        SELECT coalesce(sum(bytes),0)::bigint AS total,
        coalesce(sum(bytes) FILTER(WHERE artifact_id=$1),0)::bigint AS artifact FROM sizes""", artifact,
    )


async def attach(c, outbox, revision, editable=False):
    await c.execute(
        """UPDATE outbox SET visual_revision_id=$2,visual_editable=$3
        WHERE id=$1 AND state='pending' AND visual_revision_id IS NULL""",
        outbox, revision, editable,
    )


async def drawing_slot(c, world, routine, at, needs):
    if not (
        enabled(world.cfg) and world.cfg["visual_autonomous"]
        and routine.kind in ("read", "review") and needs["energy"] >= 0.35
        and needs["attention"] >= 0.35 and needs["load"] < 0.65
        and routine.end > at + timedelta(minutes=2)
    ):
        return None
    job = await c.fetchrow(
        """SELECT j.id,j.remaining_seconds FROM visual_render_job j JOIN visual_artifact a ON a.id=j.artifact_id
        WHERE j.state='draft' AND j.next_at<=$1 AND j.expires_at>$1 AND a.author IS NULL
        ORDER BY (a.goal_id IS NOT NULL) DESC,j.next_at,j.id LIMIT 1""", at,
    )
    if job:
        from .world import Slot

        return Slot("draw", at, min(routine.end, at + timedelta(seconds=job["remaining_seconds"])),
                    "independent: drawing " + job["id"])
    return None


async def checkpoint(c, activity, at, origin, status):
    elapsed = max(0, int((at - activity["starts"]).total_seconds()))
    key = activity["reason"].removeprefix("independent: drawing ")
    await c.execute("SELECT pg_advisory_xact_lock($1)", STORE_LOCK)
    job = await c.fetchrow(
        "SELECT remaining_seconds,checkpoint FROM visual_render_job WHERE id=$1 AND state='draft' FOR UPDATE",
        key,
    )
    if not job:
        return
    seconds = max(0, job["remaining_seconds"] - elapsed)
    complete = not seconds
    progress = job["checkpoint"]
    items = progress["completed"] + progress["remaining"]
    planned_seconds = progress["planned_seconds"]
    completed = len(items) * (planned_seconds - seconds) // planned_seconds
    await c.execute(
        """UPDATE visual_render_job SET remaining_seconds=$2,state=$3,next_at=$4,checkpoint=$5 WHERE id=$1""",
        key, seconds, "pending" if complete else "draft", at,
        {**progress, "completed": items[:completed], "remaining": items[completed:]},
    )
    if complete:
        await c.execute(
            """UPDATE visual_artifact SET status='pending',updated_at=$2
            WHERE id=(SELECT artifact_id FROM visual_render_job WHERE id=$1) AND current_revision IS NULL""",
            key, at,
        )
    await event(c, at, "visual.composed" if complete else "visual.checkpoint", key,
                parent_id=origin, remaining_seconds=seconds, activity_status=status)


class RenderFailure(ValueError):
    def __init__(self, code, retry=False):
        super().__init__(code)
        self.code, self.retry = code, retry


def outputs(data, key, cfg):
    try:
        if data["request_id"] != key or data["status"] != "ok" or data["schema_version"] != 1:
            raise ValueError()
        payload = data["artifacts"]
        png = base64.b64decode(payload["png"]["data"], validate=True)
        scene_text = payload["excalidraw"]["data"].encode()
        scene = json.loads(scene_text)
        dimensions = data["dimensions"]
        png_hash, scene_hash = digest(png), digest(scene_text)
        if (
            not png.startswith(b"\x89PNG\r\n\x1a\n") or png[12:16] != b"IHDR"
            or struct.unpack(">II", png[16:24]) != (dimensions["width"], dimensions["height"])
            or not (1 <= dimensions["width"] <= 2400 and 1 <= dimensions["height"] <= 2000)
            or png_hash != payload["png"]["sha256"] or scene_hash != payload["excalidraw"]["sha256"]
            or not 0 < len(png) <= cfg["visual_preview_bytes"] or len(scene_text) > 1_000_000
            or scene["type"] != "excalidraw" or scene["version"] != 2 or not scene["elements"]
            or scene.get("files") or data["engine"] != "excalidraw-0.18.1"
        ):
            raise ValueError()
    except (KeyError, ValueError, TypeError, AttributeError, struct.error, binascii.Error):
        raise RenderFailure("invalid_render_output") from None
    return png, scene, {
        "engine": data["engine"], "schema_version": 1, "dimensions": dimensions,
        "png_sha256": png_hash, "scene_sha256": scene_hash,
    }


class Renderer:
    def __init__(self, world, session, clock=now):
        self.world, self.cfg, self.session, self.clock = world, world.cfg, session, clock
        self.url = os.getenv("CELINE_RENDERER_URL", "http://celine-renderer:8080").rstrip("/")

    async def health(self):
        if not enabled(self.cfg):
            return "DISABLED"
        try:
            async with self.session.get(self.url + "/health", allow_redirects=False,
                                        timeout=aiohttp.ClientTimeout(total=3)) as response:
                if response.status != 200:
                    return "UNAVAILABLE"
                status = await response.json()
                return "AVAILABLE" if status.get("ok") is True and status.get("enabled", True) else "UNAVAILABLE"
        except (TimeoutError, aiohttp.ClientError, ValueError, AttributeError):
            return "UNAVAILABLE"

    async def claim(self, c, at):
        async with c.transaction():
            await c.execute("SELECT pg_advisory_xact_lock($1)", STORE_LOCK)
            if await render_budget_exhausted(c, self.world, at):
                return None
            if await c.fetchval(
                "SELECT count(*) FROM visual_render_job WHERE state='rendering' AND lease_until>$1", at
            ) >= self.cfg["visual_concurrency"]:
                return None
            job = await c.fetchrow(
                """UPDATE visual_render_job j SET state='rendering',attempts=attempts+1,
                lease_until=$1::timestamptz+make_interval(secs=>$2::integer),lease_token=$3
                FROM visual_revision r WHERE r.id=j.revision_id AND j.id=(
                    SELECT candidate.id FROM visual_render_job candidate
                    JOIN visual_artifact a ON a.id=candidate.artifact_id
                    WHERE candidate.expires_at>$1 AND candidate.attempts<$4
                    AND ((candidate.state IN ('pending','retry') AND candidate.next_at<=$1)
                    OR (candidate.state='rendering' AND candidate.lease_until<=$1))
                    ORDER BY (a.author IS NOT NULL) DESC,candidate.next_at,candidate.id
                    FOR UPDATE OF candidate SKIP LOCKED LIMIT 1
                ) RETURNING j.*,r.specification""", at, self.cfg["visual_timeout"] + 15,
                uuid.uuid4().hex, self.cfg["visual_retry_limit"],
            )
            if job:
                await count(c, at.astimezone(self.world.zone), "visual.render")
            return job

    async def request(self, job):
        spec = {**job["specification"], "schema_version": 1, "request_id": job["id"],
                "formats": ["png", "excalidraw"]}
        async with self.session.post(
            self.url + "/render", json=spec, allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=self.cfg["visual_timeout"]),
        ) as response:
            if response.status == 429:
                raise RenderFailure("renderer_busy", retry=True)
            if response.status == 504:
                raise RenderFailure("render_timeout", retry=True)
            if response.status == 500:
                raise RenderFailure("renderer_failed", retry=True)
            if response.status >= 500:
                raise RenderFailure("renderer_unavailable", retry=True)
            if response.status == 413:
                raise RenderFailure("renderer_resource_limit")
            if response.status != 200:
                raise RenderFailure("renderer_rejected_specification")
            data = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                data.extend(chunk)
                if len(data) > MAX_REPLY_BYTES:
                    raise RenderFailure("renderer_output_limit")
        try:
            return outputs(json.loads(data), job["id"], self.cfg)
        except (ValueError, UnicodeError) as exc:
            if isinstance(exc, RenderFailure):
                raise
            raise RenderFailure("invalid_render_response") from None

    async def complete(self, c, job, result):
        at = self.clock()
        png, scene, metadata = result
        async with c.transaction():
            await c.execute("SELECT pg_advisory_xact_lock($1)", STORE_LOCK)
            row = await c.fetchrow(
                """SELECT j.id,a.author,a.current_revision,r.previous_id,r.origin,r.number,r.summary,r.purpose
                FROM visual_render_job j JOIN visual_artifact a ON a.id=j.artifact_id
                JOIN visual_revision r ON r.id=j.revision_id
                WHERE j.id=$1 AND j.lease_token=$2 AND j.state='rendering' AND j.lease_until>$3
                FOR UPDATE OF a,j""", job["id"], job["lease_token"], at,
            )
            if not row:
                return
            if row["current_revision"] != row["previous_id"]:
                raise RenderFailure("stale_revision")
            used = await storage(c, job["artifact_id"])
            additional = len(png) + len(encoded(scene))
            if (used["total"] + additional > self.cfg["visual_storage_bytes"]
                or used["artifact"] + additional > self.cfg["visual_artifact_bytes"]):
                raise RenderFailure("artifact_storage_limit")
            await c.execute(
                """UPDATE visual_revision SET preview=$2,scene=$3,rendering=$4,content_hash=$5,ready_at=$6
                WHERE id=$1""",
                job["revision_id"], png, scene, metadata, metadata["scene_sha256"], at,
            )
            await c.execute(
                """UPDATE visual_artifact SET current_revision=$2,updated_at=$3,status='ready',
                title=$4,category=$5,summary=$6,purpose=$7 WHERE id=$1""",
                job["artifact_id"], job["revision_id"], at,
                job["specification"]["title"], job["specification"]["type"], row["summary"], row["purpose"],
            )
            await c.execute(
                """UPDATE visual_render_job SET state='completed',finished_at=$2,lease_token=NULL,
                lease_until=NULL,error=NULL WHERE id=$1""", job["id"], at,
            )
            await c.execute(
                """UPDATE outbox SET due=least(due,$2) WHERE visual_revision_id=$1
                AND state='pending' AND error='awaiting_visual'""", job["revision_id"], at,
            )
            origin = await event(c, at, "visual.rendered", job["revision_id"],
                                 actor=row["author"] or "world", parent_id=row["origin"],
                                 artifact=job["artifact_id"], revision=row["number"])
            if row["author"] is None:
                await mental_state.queue(
                    c, "visual-integrate:" + job["revision_id"], "visual_rendered", origin, at, at,
                    observation={"revision": job["revision_id"]},
                )
            if row["author"] is None and self.cfg.get("proactive") and self.cfg.get("visual_sharing"):
                await schedule(c, at, "visual.share", "visual-share:" + job["id"],
                               {"revision": job["revision_id"]}, origin)

    async def fail(self, c, job, failure):
        at = self.clock()
        retry = failure.retry and job["attempts"] < self.cfg["visual_retry_limit"] and at < job["expires_at"]
        async with c.transaction():
            changed = await c.fetchval(
                """UPDATE visual_render_job SET state=$3,lease_token=NULL,lease_until=NULL,
                error=$4,next_at=$5,finished_at=$6 WHERE id=$1 AND lease_token=$2 RETURNING id""",
                job["id"], job["lease_token"], "retry" if retry else "failed", failure.code,
                at + timedelta(seconds=min(300, 15 * 2 ** job["attempts"])), None if retry else at,
            )
            if changed and not retry:
                await mark_failed(c, job["artifact_id"], job["revision_id"], at)
            if changed:
                await event(c, at, "visual.render_failed", job["id"],
                            code=failure.code, attempt=job["attempts"], retry=retry)

    async def work(self, c):
        if not enabled(self.cfg):
            return False
        at = self.clock()
        job = await self.claim(c, at)
        if not job:
            return False
        from .observatory import runtime
        runtime.stage("claim")
        try:
            with runtime.external("renderer"):
                result = await self.request(job)
            runtime.stage("store")
            await self.complete(c, job, result)
        except RenderFailure as failure:
            runtime.stage("failure", outcome="render failed")
            await self.fail(c, job, failure)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            runtime.stage("failure", outcome="render failed")
            await self.fail(c, job, RenderFailure("renderer_unavailable", retry=True))
        return True


async def mark_failed(c, artifact, revision, at):
    await c.execute(
        "UPDATE visual_artifact SET status='failed',updated_at=$2 WHERE id=$1 AND current_revision IS NULL",
        artifact, at,
    )
    await c.execute(
        """UPDATE outbox SET due=least(due,$2) WHERE visual_revision_id=$1
        AND state='pending' AND error='awaiting_visual'""", revision, at,
    )


async def cleanup(c, cfg, at):
    await c.execute("SELECT pg_advisory_xact_lock($1)", STORE_LOCK)
    dead = await c.fetch(
        """UPDATE visual_render_job SET state='cancelled',error='job_expired',finished_at=$1,
        lease_token=NULL,lease_until=NULL WHERE (state IN ('draft','pending','retry') AND expires_at<=$1)
        OR (state='rendering' AND lease_until<=$1 AND (expires_at<=$1 OR attempts>=$2))
        RETURNING artifact_id,revision_id""", at, cfg["visual_retry_limit"],
    )
    for row in dead:
        await mark_failed(c, row["artifact_id"], row["revision_id"], at)
    await c.execute(
        """DELETE FROM visual_artifact a WHERE updated_at<$1
        AND NOT EXISTS(SELECT FROM visual_render_job j WHERE j.artifact_id=a.id
            AND j.state IN ('draft','pending','rendering','retry'))
        AND NOT EXISTS(SELECT FROM visual_revision r JOIN outbox o ON o.visual_revision_id=r.id
            WHERE r.artifact_id=a.id AND o.state IN ('pending','sending','uncertain'))""",
        at - timedelta(days=cfg["visual_retention_days"]),
    )
    await c.execute(
        """DELETE FROM visual_revision r USING visual_artifact a WHERE r.artifact_id=a.id
        AND r.id IS DISTINCT FROM a.current_revision AND r.created_at<$1
        AND NOT EXISTS(SELECT FROM visual_render_job j WHERE j.revision_id=r.id
            AND j.state IN ('draft','pending','rendering','retry'))
        AND NOT EXISTS(SELECT FROM visual_revision child JOIN visual_render_job j ON j.revision_id=child.id
            WHERE child.previous_id=r.id AND j.state IN ('draft','pending','rendering','retry'))
        AND NOT EXISTS(SELECT FROM outbox o WHERE o.visual_revision_id=r.id
            AND o.state IN ('pending','sending','uncertain'))""",
        at - timedelta(days=cfg["visual_revision_days"]),
    )


async def erase(c, author):
    """Remove participant drawings and dependent delivery records under the erasure locks."""
    drawings = await c.fetch(
        """SELECT a.id FROM visual_artifact a WHERE a.author=$1 OR EXISTS(
        SELECT FROM visual_revision r JOIN visual_evidence v ON v.revision_id=r.id
        JOIN event e ON e.id=v.origin WHERE r.artifact_id=a.id AND e.actor=$1)""", author,
    )
    artifacts = [row["id"] for row in drawings]
    await c.execute(
        """DELETE FROM intention WHERE kind='SHARE_ARTIFACT'
        AND (author=$1 OR payload->>'artifact'=ANY($2::text[]))""", author, artifacts,
    )
    if not artifacts:
        return
    await c.execute(
        """DELETE FROM outbox o USING visual_revision r WHERE o.visual_revision_id=r.id
        AND r.artifact_id=ANY($1::text[])""", artifacts,
    )
    await c.execute(
        """DELETE FROM event WHERE (kind LIKE 'visual.%' OR kind='discord.message.sent') AND
        (detail->>'artifact'=ANY($1::text[]) OR ref IN (
          SELECT id FROM visual_revision WHERE artifact_id=ANY($1::text[]))
        OR detail->>'visual_revision' IN (SELECT id FROM visual_revision WHERE artifact_id=ANY($1::text[])))""",
        artifacts,
    )
    await c.execute("DELETE FROM visual_artifact WHERE id=ANY($1::text[])", artifacts)
