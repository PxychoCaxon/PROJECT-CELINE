"""Cognition Observatory v1, installed on the existing gateway."""

import asyncio
import time
from pathlib import Path

import asyncpg
from aiohttp import web

from . import runtime, queries
from .catalog import CAT
from .security import Access, HEADERS
from .settings import settings

STATIC = Path(__file__).with_name("static")


def install(app, pool, world, state, bridge, voice, voice_error, language):
    access = Access()
    runtime.enabled = bool(access.keys)
    slots = asyncio.Semaphore(1)
    streams = asyncio.Semaphore(8)

    @web.middleware
    async def frontend_only(request, handler):
        if request.path in ("/health", "/presence") and (
            request.host.lower() == access.tail_host
            or "X-Forwarded-For" in request.headers
            or "Tailscale-User-Login" in request.headers
        ):
            raise web.HTTPNotFound()
        return await handler(request)

    if access.tail_host:
        app.middlewares.append(frontend_only)

    def health(role):
        tick = state["last_tick"]
        result = dict(
            zone=world.zone.key,
            scheduler=tick is not None
            and time.monotonic() - tick < max(60, world.cfg["heartbeat_seconds"] * 3),
            discord=bridge().is_ready(),
            visual=world.cfg.get("visual_enabled", False),
            voice=voice.status
            if voice
            else "unavailable"
            if voice_error
            else "disabled",
            turn=voice.turn_state if voice else None,
            warnings=len(runtime.errors),
        )
        if role == "owner":
            result.update(presence=state["desired"], projected=bridge().projection.last)
        return result

    async def stream(req):
        role = access.authorize(req)
        if streams.locked():
            raise web.HTTPTooManyRequests()
        async with streams:
            response = web.StreamResponse(
                headers={**HEADERS, "Content-Type": "text/event-stream"}
            )
            await response.prepare(req)
            last = None
            sent = 0
            known = set()
            cursor = req.headers.get("Last-Event-ID", "").split("-")
            resume = False
            if (
                len(cursor) == 2
                and cursor[0] == runtime.instance
                and cursor[1].isascii()
                and cursor[1].isdigit()
                and len(cursor[1]) < 18
            ):
                revision = int(cursor[1])
                if (
                    runtime.history
                    and runtime.history[-1]["revision"] <= revision <= runtime.revision
                ):
                    resume = True
                    known = {
                        run["id"]
                        for run in runtime.history
                        if run["revision"] <= revision
                    }
            try:
                while req.transport and not req.transport.is_closing():
                    rev = runtime.revision
                    if last != rev or time.monotonic() - sent >= 10:
                        runs = [r for r in runtime.history if r["id"] not in known]
                        data = dict(
                            instance=runtime.instance,
                            revision=rev,
                            at=runtime.stamp(),
                            invalidation=runtime.invalidation,
                            workers=runtime.workers,
                            health=health(role),
                            active=list(runtime.active.values()),
                            runs=runs,
                            reset=last is None and not resume,
                        )
                        if role != "owner":
                            for k in ("active", "runs"):
                                data[k] = [
                                    {a: b for a, b in r.items() if a != "job"}
                                    for r in data[k]
                                ]
                        if role != "view" and last != rev:
                            data["errors"] = list(runtime.errors)
                        known = {r["id"] for r in runtime.history}
                        # The span schema contains no user content. Scrub only dynamic strings.
                        data["health"] = access.clean(data["health"])
                        if data.get("errors"):
                            data["errors"] = access.clean(data["errors"])
                        wire = (
                            f"id: {runtime.instance}-{rev}\ndata: ".encode()
                            + access.serialize(data)
                            + b"\n\n"
                        )
                        async with asyncio.timeout(4):
                            await response.write(wire)
                        last, sent = rev, time.monotonic()
                    await asyncio.sleep(0.25)
            except (ConnectionError, TimeoutError):
                pass
            return response

    async def read(c, op, q, role):
        if op == "snapshot":
            return dict(
                **await queries.snapshot(c, role == "owner"), health=health(role)
            )
        if op == "operations" and role != "view":
            return await queries.operations(c, world, language)
        if op == "neighbors" and role == "owner":
            return await queries.neighborhood(c, q)
        name = q.get("table")
        diagnostics = (
            role == "diagnostics"
            and op in ("records", "coverage")
            and name in CAT
            and CAT[name]["page"] == "Diagnostics"
        )
        if role != "owner" and not diagnostics:
            raise web.HTTPForbidden()
        if op == "ledger" and role == "owner":
            return await queries.ledger(c, q)
        if name not in CAT:
            raise web.HTTPBadRequest()
        if op == "records":
            return await queries.records(c, name, q)
        if op == "coverage":
            return await queries.coverage(c, name)
        if op == "asset" and name == "visual_revision":
            revision = q["id"]
            row = await c.fetchrow(
                "SELECT preview,scene FROM visual_revision WHERE id=$1", revision
            )
            if (
                row
                and q.get("format") == "png"
                and row["preview"]
                and row["preview"].startswith(b"\x89PNG\r\n\x1a\n")
                and len(row["preview"]) <= world.cfg["visual_preview_bytes"]
            ):
                return web.Response(
                    body=row["preview"], content_type="image/png", headers=HEADERS
                )
            if row and q.get("format") == "scene" and row["scene"]:
                return row["scene"]
            raise web.HTTPNotFound()
        raise web.HTTPBadRequest()

    async def api(req):
        role = access.authorize(req)
        op = req.match_info["op"]
        try:
            q = await req.json()
            queries.check(isinstance(q, dict))
            if op == "session":
                result = dict(role=role, catalog=CAT, health=health(role))
            elif op == "settings":
                if role != "owner":
                    raise web.HTTPForbidden()
                result = settings(world, voice, language)
            else:
                async with asyncio.timeout(4), slots, pool.acquire(timeout=1) as c:
                    async with c.transaction(
                        readonly=True, isolation="repeatable_read"
                    ):
                        await c.execute("SET LOCAL statement_timeout='2000ms'")
                        result = await read(c, op, q, role)
            if isinstance(result, web.Response):
                return result
            return web.Response(
                body=access.encode(result),
                content_type="application/json",
                headers=HEADERS,
            )
        except (
            KeyError,
            ValueError,
            TypeError,
            AttributeError,
            OverflowError,
            RecursionError,
            asyncpg.DataError,
        ):
            raise web.HTTPBadRequest()
        except (TimeoutError, asyncpg.PostgresError, asyncpg.InterfaceError, OSError):
            raise web.HTTPServiceUnavailable()

    async def asset(req):
        return web.FileResponse(
            STATIC / req.match_info.get("file", "index.html"), headers=HEADERS
        )

    app.router.add_get("/", asset)
    app.router.add_get(r"/ui/{file:app\.js|atlas\.js|style\.css}", asset)
    app.router.add_get("/api/v1/live", stream, allow_head=False)
    app.router.add_post("/api/v1/{op}", api)
