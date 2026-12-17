import asyncio
import contextlib
import hmac
import os
import signal
import time

import aiohttp
from aiohttp import web

from .bridge import Bridge
from .db import log, migrate, now, open_pool
from .discord_voice import DiscordVoice
from .engine import Engine
from .language import Character, Language
from .workers import Workers
from .world import World
from .voice_calls import VoiceSettings, recover
from . import mental_state, visual_store
from .autonomy import poll_opportunities
from .experience import Experience
from .media import PublicHTTP
from .observatory import install, runtime


async def serve():
    world, card = World(), Character()
    engine = Engine(world, card.digest)
    pool = await open_pool()
    public = PublicHTTP()
    async with pool, aiohttp.ClientSession() as session, public.session:
        await migrate(pool)
        language = Language.from_env(session, card, world)
        language.pool = pool
        log("inference.configured", **language.diagnostics())
        voice_error = None
        try:
            settings = VoiceSettings.from_env()
        except ValueError as exc:
            settings, voice_error = None, str(exc)
            log("voice.configuration_error", error=voice_error)
        voice = DiscordVoice(settings, pool, engine, language) if settings else None
        bridge = Bridge(pool, engine, session, voice=voice)
        if voice:
            voice.bridge = bridge
        workers = Workers(pool, engine, language, bridge)
        workers.voice = voice
        renderer = visual_store.Renderer(world, session)
        workers.experience = Experience(
            world, language, public, authorized=bridge.allowed
        )
        interval = world.cfg["heartbeat_seconds"]
        state = {"last_tick": None, "desired": None, "gateway_error": None}

        async def heartbeat(c):
            runtime.stage("advance")
            at = now()
            async with c.transaction():
                activity = await engine.advance(c, at, batch=True)
                cursor = await c.fetchval("SELECT cursor_at FROM world")
                if cursor >= at:
                    runtime.stage("opportunities")
                    await poll_opportunities(c, world, at)
                    await c.execute("DELETE FROM provider_cache WHERE expires<=$1", at)
                    await c.execute(
                        """UPDATE inbound SET state='expired' WHERE state='pending'
                        AND id LIKE 'voice:%' AND at<$1::timestamptz-interval '2 minutes'""", at,
                    )
                    await c.execute(
                        """UPDATE inbound SET observations='[]',attachments='[]'
                        WHERE state!='pending' AND (observations!='[]' OR attachments!='[]')
                        AND at < $1::timestamptz - make_interval(days=>$2::integer)""",
                        at,
                        world.cfg["working_days"],
                    )
            if cursor < at:
                return True
            runtime.stage("presence")
            desired = world.presence(activity["kind"], activity["starts"])
            if activity["kind"] == "read" and activity["reason"].startswith(
                "independent: "
            ):
                desired = (
                    desired[0],
                    "reading about "
                    + activity["reason"].removeprefix("independent: ")[:90],
                )
            state.update(
                last_tick=time.monotonic(),
                desired=desired,
            )
            return False

        async def cognition(c):
            return await mental_state.work(c, world, now())

        async def visual_retention(c):
            runtime.stage("cleanup")
            async with c.transaction():
                await visual_store.cleanup(c, world.cfg, now())
            return False

        async def health(req):
            tick = state["last_tick"]
            fresh = tick is not None and time.monotonic() - tick < max(60, 3 * interval)
            try:
                async with asyncio.timeout(3):
                    database = await pool.fetchval(
                        "SELECT EXISTS(SELECT 1 FROM celine_migration)"
                    )
            except Exception:
                database = False
            ready = bool(fresh and database and bridge.is_ready())
            return web.json_response(
                {
                    "ok": ready,
                    "gateway_connected": bridge.is_ready(),
                    "gateway_error": None
                    if bridge.is_ready()
                    else state["gateway_error"],
                    "database": database,
                    "inference_configured": True,
                    "scheduler": fresh,
                    "voice": {
                        "status": voice.status if voice else "unavailable" if voice_error else "disabled",
                        "turn": voice.turn_state if voice else "idle",
                        "error": voice.configuration_error if voice else voice_error,
                    },
                },
                status=200 if ready else 503,
            )

        async def presence(req):
            secret = os.getenv("CELINE_CONTROL_SECRET", "")
            if not secret or not hmac.compare_digest(
                req.headers.get("Authorization", "").encode(),
                ("Bearer " + secret).encode(),
            ):
                raise web.HTTPUnauthorized()
            try:
                data = await req.json()
                desired = (data["status"], data["activity_text"])
            except (ValueError, TypeError, KeyError):
                raise web.HTTPBadRequest()
            if desired != state["desired"]:
                return web.json_response(
                    {"ok": False, "error": "conflicts_with_world"}, status=409
                )
            await bridge.project(desired)
            sent = bridge.is_ready() and bridge.projection.last == desired
            return web.json_response(
                {"ok": sent, "gateway_sent": sent}, status=200 if sent else 503
            )

        async def projection():
            while True:
                try:
                    if state["desired"]:
                        await bridge.project(state["desired"])
                except Exception as e:
                    log("presence.error", error=type(e).__name__)
                await asyncio.sleep(2)

        async def gateway():
            nonlocal bridge
            while True:
                recovery = asyncio.create_task(bridge.reconcile())
                try:
                    await bridge.start(os.environ["DISCORD_BOT_TOKEN"])
                except Exception as e:
                    state["gateway_error"] = type(e).__name__
                    log("gateway.unavailable", error=type(e).__name__)
                finally:
                    recovery.cancel()
                    await asyncio.gather(recovery, return_exceptions=True)
                    await bridge.close()
                await asyncio.sleep(60)
                # A failed login closes the HTTP connector. Start a fresh client only
                # after closing the previous one and draining its history reader.
                bridge = Bridge(pool, engine, session, voice=voice)
                if voice:
                    voice.bridge = bridge
                workers.bridge = bridge
                workers.experience.authorized = bridge.allowed

        app = web.Application(client_max_size=2048)
        app.add_routes([web.get("/health", health), web.post("/presence", presence)])
        install(app, pool, world, state, lambda: bridge, voice, voice_error, language)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", 8971).start()
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, stop.set)
        async with pool.acquire() as leader:
            if not await leader.fetchval("SELECT pg_try_advisory_lock(797000)"):
                raise RuntimeError("another gateway owns this world")
            async with leader.transaction():
                await recover(leader, settings, now())
            if runtime.enabled:
                try:
                    await leader.add_listener("celine_forgotten", runtime.invalidate)
                except Exception as exc:
                    log("observatory.listener_error",error=type(exc).__name__)
            leader.add_termination_listener(
                lambda _: loop.call_soon_threadsafe(stop.set)
            )
            tasks = [
                asyncio.create_task(coro)
                for coro in (
                    workers.run(797002, heartbeat, interval),
                    workers.run(797003, workers.inbox, 1),
                    workers.run(797004, workers.outbox, 1),
                    workers.run(797005, workers.experience.work, 2),
                    workers.run(797013, workers.experience.provider_health, 30),
                    workers.run(797012, cognition, 2),
                    projection(),
                    gateway(),
                    stop.wait(),
                )
            ]
            tasks.append(asyncio.create_task(workers.run(797017, visual_retention, 900)))
            if voice:
                tasks.append(asyncio.create_task(voice.run()))
            if visual_store.enabled(world.cfg):
                for key in (visual_store.RUNNER_LOCK, 797016)[:world.cfg["visual_concurrency"]]:
                    tasks.append(asyncio.create_task(workers.run(key, renderer.work, 2)))
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
            finally:
                await bridge.close()
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(serve())
    except Exception as e:
        log("service.stopped", error=type(e).__name__)
        raise SystemExit(1)
