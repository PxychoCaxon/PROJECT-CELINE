"""Discord PCM transport, local CUDA speech, and voice session supervision."""

import asyncio
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import timedelta
import gc
import os
import queue
import re
import sys
import threading
import time
from textwrap import wrap
import uuid

import discord

from . import voice_calls
from .db import enqueue, log, now
from .speech import Speech
from .speech_turns import CACHED_ACKNOWLEDGMENT, cleanup, reap, segments, turn
from .workers import DeliveryError, Workers


FRAME_BYTES = 3840  # 20 ms, 48 kHz, signed 16-bit stereo


class Utterance:
    """Collect voiced PCM with pre-roll, a wall-clock endpoint, and a hard buffer limit."""

    def __init__(self):
        self.pre_roll = deque(maxlen=10)
        self.frames = []
        self.recent = deque(maxlen=6)
        self.last_voice = None
        self.last_packet = None
        self.voiced = 0

    def push(self, pcm, speech, at):
        if (
            not self.frames
            and self.last_packet is not None
            and at - self.last_packet > 0.14
        ):
            self.pre_roll.clear()
            self.recent.clear()
            self.last_voice = None
        self.last_packet = at
        if speech:
            self.last_voice = at
        if self.frames:
            self.frames.append(pcm)
            self.voiced += speech
            return False
        self.pre_roll.append(pcm)
        self.recent.append(speech)
        self.voiced = sum(self.recent)
        if speech and self.voiced >= 4:
            self.frames = list(self.pre_roll)
            return True
        return False

    def endpoint(self, at):
        if not self.frames or (len(self.frames) < 750 and at - self.last_voice < 0.52):
            return None
        frames, count, last = self.frames, self.voiced, self.last_voice
        self.__init__()
        return (b"".join(frames), last) if count >= 5 else None

    def speculative_endpoint(self, at):
        return self.frames and self.voiced >= 5 and at - self.last_voice >= 0.26


class PCMSource(discord.AudioSource):
    def __init__(self, data, permitted):
        self.data, self.permitted = data, permitted
        self.offset = 0
        self.first_frame = None

    def read(self):
        if not self.permitted() or self.offset >= len(self.data):
            return b""
        frame = self.data[self.offset : self.offset + FRAME_BYTES]
        self.offset += len(frame)
        if self.first_frame is None:
            self.first_frame = time.monotonic()
        return frame.ljust(FRAME_BYTES, b"\0")


class DiscordAudio:
    def __init__(self, runtime, connection, call):
        self.runtime, self.connection = runtime, connection
        self.scope = call["author"], call["channel"]
        self.call_id = call["id"]
        self.purpose = call["purpose"]
        self.capture = queue.Queue(maxsize=30)
        self.generation = 0
        self.open = True
        self.closure = None
        self.connected_channel = runtime.settings.channel
        self.self_id = runtime.bridge.user.id

    def permitted(self):
        return bool(
            self.open
            and self.runtime.bridge.is_ready()
            and self.connection.is_connected()
            and self.connection.channel.id == self.connected_channel
            and self.connection._connection.can_encrypt
            and self.runtime.private_channel(self.connection.channel, self.scope[0])
        )

    def allowed(self, row):
        return (
            not row["guild"]
            and (row["author"], row["channel"]) == self.scope
            and self.runtime.bridge.allowed(row)
            and self.permitted()
        )

    async def active(self, c):
        return await c.fetchval(
            "SELECT EXISTS(SELECT FROM voice_call WHERE id=$1 AND state='connected')",
            self.call_id,
        )

    def write(self, speaker, pcm):
        # Called by voice_recv's reader thread. Bounded before crossing threads.
        if (
            speaker is None
            or speaker.id == self.self_id
            or str(speaker.id) != self.scope[0]
            or len(pcm) != FRAME_BYTES
            or not self.permitted()
        ):
            return
        stamp = time.monotonic()
        try:
            self.capture.put_nowait((stamp, pcm))
        except queue.Full:
            with suppress(queue.Empty):
                self.capture.get_nowait()
            with suppress(queue.Full):
                self.capture.put_nowait((stamp, pcm))

    def interrupt(self):
        self.generation += 1
        self.connection.stop_playing()

    def close(self, reason=None):
        self.open = False
        self.closure = self.closure or reason
        self.interrupt()
        while True:
            try:
                self.capture.get_nowait()
            except queue.Empty:
                return

    @staticmethod
    def spoken(body):
        body = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", body)
        body = re.sub(
            r"```[\s\S]*?(?:```|\Z)|`[^`]*`|(?:https?://|www\.)\S+|<[@#][^>]+>",
            " ",
            body,
        )
        body = re.sub(r"\[[^\]]+\]|[*_~#>|]", "", body)
        body = re.sub(r"\b[0-9]{15,20}\b", "", body)
        return " ".join(body.split())

    async def play(self, samples, generation):
        import numpy as np
        from scipy.signal import resample_poly

        mono = resample_poly(samples, 2, 1)
        pcm = np.repeat((np.clip(mono, -1, 1) * 32767).astype("<i2"), 2).tobytes()

        def permitted():
            return generation == self.generation and self.permitted()

        if not pcm or not permitted():
            raise DeliveryError("voice_interrupted")
        source = PCMSource(pcm, permitted)
        loop = asyncio.get_running_loop()
        done = loop.create_future()

        def complete(error):
            if not done.done():
                done.set_result(error)

        self.connection.play(
            source, after=lambda error: loop.call_soon_threadsafe(complete, error)
        )
        try:
            error = await done
            if error or source.offset != len(pcm) or not permitted():
                raise DeliveryError("voice_interrupted")
            return source.first_frame
        finally:
            if not done.done() or done.cancelled():
                self.interrupt()

    async def synthesize(self, text, cached=None):
        if cached is not None:
            return cached
        return await self.runtime.infer(self.runtime.speech.synthesize, text)

    async def deliver(self, row, body, nonce):
        start = time.monotonic()
        generation = self.generation
        chunks = iter(
            speech
            for chunk in segments(body)
            for speech in wrap(
                chunk, width=220, break_long_words=False, break_on_hyphens=False
            )
        )
        cached = None
        if (
            row["decision"] == "ACKNOWLEDGE"
            and body.casefold() == CACHED_ACKNOWLEDGMENT
            and not row["intention_id"]
        ):
            cached = self.runtime.acknowledgment
        pending = asyncio.create_task(self.synthesize(next(chunks), cached))
        first = None
        try:
            while pending:
                samples = await pending
                if first is None:
                    log(
                        "voice.first_synthesis",
                        ref=row["ref"],
                        elapsed_ms=round((time.monotonic() - start) * 1000),
                        cached=cached is not None,
                    )
                following = next(chunks, None)
                pending = (
                    asyncio.create_task(self.synthesize(following))
                    if following
                    else None
                )
                stamp = await self.play(samples, generation)
                first = first or stamp
            log(
                "voice.playout",
                ref=row["ref"],
                first_frame_ms=round((first - start) * 1000),
                complete_ms=round((time.monotonic() - start) * 1000),
                receipt=nonce,
            )
            return "voice:" + nonce
        finally:
            if pending:
                pending.cancel()
                await reap(pending)


class DiscordVoice:
    def __init__(self, settings, pool, engine, language):
        self.settings, self.pool, self.engine, self.language = (
            settings,
            pool,
            engine,
            language,
        )
        self.bridge = None
        self.speech = self.acknowledgment = None
        self.executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="celine-speech"
        )
        self.changed = asyncio.Event()
        self.audio = None
        self.session = None
        self.session_call = None
        self.retry_at = 0.0
        self.failures = 0
        self.status = "initializing"
        self.turn_state = "idle"
        self.configuration_error = None

    async def infer(self, method, *args):
        return await asyncio.get_running_loop().run_in_executor(
            self.executor, method, *args
        )

    async def initialize(self):
        import ctypes.util

        try:
            import voice_recv_dave
        except ModuleNotFoundError as exc:
            if exc.name != "voice_recv_dave":
                raise
            raise RuntimeError(
                "The gateway image is missing voice_recv_dave. Include compose.voice.yml "
                "and rebuild celine-discord-gateway with the voice build target."
            ) from exc
        from discord.ext import voice_recv

        discord.opus.load_opus(ctypes.util.find_library("opus") or "libopus.so.0")
        voice_recv_dave.install()

        class VoiceClient(voice_recv.VoiceRecvClient):
            audio = None

            def send_audio_packet(self, data, *, encode=True):
                source = getattr(threading.current_thread(), "source", None)
                if self.audio is not None and not self.audio.permitted():
                    raise DeliveryError("voice_interrupted")
                if isinstance(source, PCMSource) and not source.permitted():
                    raise DeliveryError("voice_interrupted")
                # Surface socket errors to AudioPlayer before it confirms playout.
                self.sequence = (self.sequence + 1) & 0xFFFF
                count = discord.opus.Encoder.SAMPLES_PER_FRAME
                opus = self.encoder.encode(data, count) if encode else data
                self._connection.send_packet(self._get_voice_packet(opus))
                self.timestamp = (self.timestamp + count) & 0xFFFFFFFF

        self.voice_recv, self.client_class = voice_recv, VoiceClient
        self.listen_receive = voice_recv_dave.listen
        self.receive_summary = voice_recv_dave.summary
        self.status = "idle"

    def load_speech(self):
        config = self.settings
        speech = Speech(
            compute=config.compute,
            steps=config.steps,
            device_index=config.device,
            design=os.getenv("CELINE_VOICE_DESIGN", "female, low pitch"),
            reference=os.getenv("CELINE_VOICE_REFERENCE") or None,
            reference_text=os.getenv("CELINE_VOICE_REFERENCE_TEXT") or None,
        )
        acknowledgment = speech.synthesize(CACHED_ACKNOWLEDGMENT)
        # Execute both backends on the selected device, including lazy CUDA linkage.
        speech.transcribe(self.recognition_pcm(acknowledgment, Speech.output_rate))
        self.speech, self.acknowledgment = speech, acknowledgment
        log(
            "voice.cuda.ready",
            device=str(speech.device),
            compute=config.compute,
            steps=config.steps,
        )

    def unload_speech(self):
        self.speech = self.acknowledgment = None
        gc.collect()
        torch = sys.modules.get("torch")
        if torch is not None and torch.cuda.is_initialized():
            torch.cuda.empty_cache()

    @staticmethod
    def recognition_pcm(samples, sample_rate):
        from scipy.signal import resample_poly

        return resample_poly(samples, Speech.input_rate, sample_rate)

    def channel(self):
        if not self.bridge or not self.bridge.is_ready():
            raise ValueError("Discord gateway is unavailable")
        channel = self.bridge.get_channel(self.settings.channel)
        if (
            not isinstance(channel, discord.VoiceChannel)
            or channel.guild.id != self.settings.guild
        ):
            raise ValueError(
                "Configured Discord channel is missing, inaccessible, or is not an ordinary voice channel"
            )
        if channel.guild.me is None:
            raise ValueError(
                "Bot membership in the configured voice guild is unavailable"
            )
        permissions = channel.permissions_for(channel.guild.me)
        if not (permissions.view_channel and permissions.connect and permissions.speak):
            raise ValueError(
                "Configured voice channel requires View Channel, Connect and Speak"
            )
        return channel

    def addressable(self, row):
        if (
            self.status in ("initializing", "unavailable")
            or row["guild"]
            or not self.bridge.is_ready()
            or not self.bridge.allowed(row)
        ):
            return False
        try:
            self.channel()
        except ValueError:
            return False
        return True

    def can_invite(self, row, destination):
        return destination == self.settings.url and self.addressable(row)

    def participant_present(self, author):
        try:
            return int(author) in self.channel().voice_states
        except ValueError:
            return False

    def private_channel(self, channel, author):
        states = channel.voice_states
        bot_id, member_id = self.bridge.user.id, int(author)
        if member_id not in states or set(states) - {member_id, bot_id}:
            return False
        bot_state = states.get(bot_id)
        return bool(
            bot_state
            and not (
                bot_state.deaf
                or bot_state.mute
                or bot_state.self_deaf
                or bot_state.self_mute
            )
        )

    def state_changed(self, reason=None):
        if self.audio and not self.audio.permitted():
            self.audio.close(reason)
        self.changed.set()

    async def request(self, c, msg, proposal, snapshot, origin, at):
        call = await voice_calls.current(c)
        scope = msg["author"], msg["channel"]
        same_call = call and (call["author"], call["channel"]) == scope
        if proposal["voice_request"] == "leave":
            if same_call:
                await voice_calls.transition(
                    c, call, "ended", "participant_requested", at
                )
                return "VOICE_ENDING"
            return "VOICE_NO_ACTIVE_CALL"
        if not self.addressable(msg):
            return "VOICE_UNAVAILABLE"
        if call:
            if same_call and call["state"] == "invited" and call["expires_at"] > at:
                if await voice_calls.transition(
                    c, call, "waiting", "participant_accepted", at
                ):
                    return "VOICE_WAITING"
            return "VOICE_ALREADY_REQUESTED" if same_call else "VOICE_OCCUPIED"
        if at - msg["at"] >= timedelta(seconds=self.settings.waiting):
            return "VOICE_REQUEST_EXPIRED"
        if not await voice_calls.available(c, self.engine.world, scope, at):
            return "VOICE_UNAVAILABLE"
        purpose = {
            "participant_request": proposal["voice_evidence"],
            "topic": snapshot.get("thread", {}).get("unresolved")
            if snapshot.get("thread")
            else None,
            "message": msg["id"],
            "recent_dialogue": [
                {"role": turn["role"], "body": turn["body"]}
                for turn in snapshot["history"][-4:]
            ],
        }
        created = await voice_calls.create(c, self.settings, msg, origin, purpose, at)
        return "VOICE_WAITING" if created else "VOICE_OCCUPIED"

    async def update(self, call, state, reason):
        async with self.pool.acquire() as c, c.transaction():
            changed = await voice_calls.transition(c, call, state, reason, now())
        if changed:
            self.status = state
        return changed

    async def stop_session(self):
        task, self.session = self.session, None
        if self.audio:
            self.audio.close()
        if task:
            task.cancel()
            await reap(task)
        self.session_call = None
        self.turn_state = "idle"
        self.retry_at = 0.0
        self.failures = 0

    async def tick(self):
        if not self.bridge or not self.bridge.is_ready():
            await self.stop_session()
            self.status = "gateway_unavailable"
            return
        try:
            channel = self.channel()
        except ValueError as exc:
            error = str(exc)
            if self.configuration_error != error:
                log("voice.configuration_error", error=error)
            self.configuration_error = error
            await self.stop_session()
            async with self.pool.acquire() as c:
                call = await voice_calls.current(c)
            if call:
                await self.update(call, "failed", "channel_unavailable")
            self.status = "channel_unavailable"
            return
        self.configuration_error = None
        async with self.pool.acquire() as c:
            call = await voice_calls.current(c)
            if call:
                if await c.fetchval(
                    "SELECT ends<=$1 FROM activity WHERE status='active'", now()
                ):
                    async with c.transaction():
                        await self.engine.advance(c, now())
                eligible = await voice_calls.available(
                    c, self.engine.world, (call["author"], call["channel"]), now()
                )
                if (
                    call["invitation"]
                    and call["state"] in ("invited", "waiting")
                    and call["detail"] != "participant_accepted"
                ):
                    delivery = await c.fetchval(
                        "SELECT state FROM outbox WHERE id=$1", call["invitation"]
                    )
                    pref = await c.fetchval(
                        "SELECT outreach FROM preference WHERE author=$1",
                        call["author"],
                    )
                else:
                    delivery, pref = None, None
        if not call:
            await self.stop_session()
            self.status = "idle"
            return
        if self.session and self.session_call != call["id"]:
            await self.stop_session()
        author = int(call["author"])
        present = author in channel.voice_states
        private = present and not set(channel.voice_states) - {
            author,
            self.bridge.user.id,
        }
        if call["destination"] != self.settings.url or not self.bridge.allowed(
            {**call, "guild": None}
        ):
            await self.stop_session()
            await self.update(call, "ended", "configuration_changed")
        elif not call["opened"] and call["expires_at"] <= now():
            await self.stop_session()
            await self.update(call, "expired", "participant_wait_elapsed")
        elif call["state"] == "invited":
            self.status = "invited"
            if delivery in ("expired", "failed", "uncertain"):
                await self.update(call, "failed", "invitation_" + delivery)
        elif pref is False and call["state"] == "waiting":
            await self.update(call, "ended", "outreach_disabled")
        elif call["state"] == "waiting" and (not private or not eligible):
            self.status = "waiting"
        elif not private or not eligible:
            await self.stop_session()
            reason = (
                "world_unavailable"
                if not eligible
                else "channel_not_private"
                if present
                else "participant_left"
            )
            await self.update(call, "ended", reason)
        elif self.session and self.session.done():
            task = self.session
            self.session = None
            try:
                reason = task.result()
            except asyncio.CancelledError:
                reason = "transport_cancelled"
            except (discord.Forbidden, discord.NotFound) as exc:
                await self.update(call, "failed", type(exc).__name__)
                return
            except Exception as exc:
                reason = "transport_failure"
                log("voice.transport_error", error=type(exc).__name__, detail=str(exc))
            if reason in (
                "inactivity",
                "privacy_or_permissions",
                "participant_left",
                "channel_not_private",
                "bot_moved",
                "bot_removed",
            ):
                await self.update(call, "ended", reason)
                return
            if reason == "inference_unavailable":
                await self.update(call, "failed", reason)
                return
            self.failures += 1
            if self.failures >= 4:
                await self.update(call, "failed", reason)
            else:
                self.retry_at = time.monotonic() + 2**self.failures
                await self.update(call, "reconnecting", reason)
        elif not self.session and time.monotonic() >= self.retry_at:
            if self.session_call != call["id"]:
                self.failures = 0
            if await self.update(call, "connecting", "participant_present"):
                self.session_call = call["id"]
                self.session = asyncio.create_task(self.converse(channel, call))

    async def run(self):
        try:
            try:
                await self.initialize()
            except Exception as exc:
                self.status = "unavailable"
                self.configuration_error = str(exc)
                log(
                    "voice.inference_unavailable",
                    error=type(exc).__name__,
                    detail=str(exc),
                )
                async with self.pool.acquire() as c, c.transaction():
                    call = await voice_calls.current(c)
                    if call:
                        await voice_calls.transition(
                            c, call, "failed", "inference_unavailable", now()
                        )
            while True:
                if self.status != "unavailable":
                    try:
                        await self.tick()
                    except Exception as exc:
                        await self.stop_session()
                        log("voice.supervisor_error", error=type(exc).__name__)
                self.changed.clear()
                with suppress(TimeoutError):
                    await asyncio.wait_for(self.changed.wait(), timeout=1)
        finally:
            await self.stop_session()
            self.executor.shutdown(wait=False, cancel_futures=True)

    async def converse(self, channel, call):
        connection = None
        audio = None
        work = None
        loading_started = False
        session = uuid.uuid4().hex
        opening = f"voice:{session}:opening"
        try:
            connection = await channel.connect(
                cls=self.client_class, timeout=12, reconnect=False, self_deaf=False
            )
            async with asyncio.timeout(8):
                while not connection._connection.can_encrypt:
                    if not connection.is_connected():
                        return "disconnected"
                    await asyncio.sleep(0.05)
            audio = self.audio = connection.audio = DiscordAudio(self, connection, call)
            if not audio.permitted():
                return "privacy_or_permissions"
            loading_started = True
            self.status = "loading_speech"
            try:
                await self.infer(self.load_speech)
            except Exception as exc:
                log("voice.inference_unavailable", error=type(exc).__name__, detail=str(exc))
                return "inference_unavailable"
            if not audio.permitted():
                return "privacy_or_permissions"
            reader = asyncio.get_running_loop().create_future()
            loop = asyncio.get_running_loop()

            def stopped(error):
                if not reader.done():
                    reader.set_result(error or "reader_stopped")

            class Sink(self.voice_recv.AudioSink):
                def wants_opus(self):
                    return False

                def write(self, user, data):
                    audio.write(user, data.pcm)

                def cleanup(self):
                    pass

            await self.listen_receive(
                connection,
                Sink(),
                after=lambda error: loop.call_soon_threadsafe(stopped, error),
            )
            workers = Workers(
                self.pool, self.engine, self.language, audio, voice_session=session
            )
            workers.voice = self
            async with self.pool.acquire() as c, c.transaction():
                current = await voice_calls.current(c)
                if (
                    not current
                    or current["id"] != call["id"]
                    or current["state"] != "connecting"
                ):
                    return "request_ended"
                if not await voice_calls.transition(
                    c, current, "connected", "dave_ready", now()
                ):
                    return "request_ended"
                if not current["opened"]:
                    at = now()
                    await enqueue(
                        c,
                        opening,
                        {**call, "guild": None},
                        "voice_opening",
                        opening,
                        at,
                        at + timedelta(seconds=50),
                    )
                    await c.execute(
                        "UPDATE voice_call SET opened=true WHERE id=$1", call["id"]
                    )
            self.status = "connected"
            log(
                "voice.dave.ready",
                call=call["id"],
                protocol=connection._connection.dave_protocol_version,
            )
            work = asyncio.create_task(self.opening(workers, opening))
            return await self.capture(audio, workers, work, reader, session)
        finally:
            try:
                if audio:
                    audio.close()
                    log("voice.dave.receive", call=call["id"], **self.receive_summary())
                self.audio = None
                if work:
                    work.cancel()
                    await reap(work)
                if connection is None and isinstance(
                    channel.guild.voice_client, self.client_class
                ):
                    connection = channel.guild.voice_client
                if connection:
                    with suppress(Exception):
                        async with asyncio.timeout(8):
                            await connection.disconnect(force=True)
            finally:
                # Queue cleanup behind any CUDA work still running after cancellation.
                if loading_started:
                    await self.infer(self.unload_speech)

    async def opening(self, workers, ref):
        try:
            async with self.pool.acquire() as c, asyncio.timeout(48):
                await c.execute("SELECT pg_advisory_lock(797018)")
                try:
                    await workers.dispatch(c)
                finally:
                    await c.execute("SELECT pg_advisory_unlock(797018)")
        finally:
            await cleanup(self.pool, ref)

    async def capture(self, audio, workers, task, reader, session):
        import numpy as np
        import webrtcvad

        vad, utterance = webrtcvad.Vad(2), Utterance()
        last_activity = time.monotonic()
        speculative = None
        utterance_ref = None
        try:
            while audio.open and audio.connection.is_connected() and not reader.done():
                if not audio.permitted():
                    return (
                        "dave_transition"
                        if not audio.connection._connection.can_encrypt
                        else "privacy_or_permissions"
                    )
                if task and task.done():
                    await reap(task)
                    task = None
                self.turn_state = (
                    "speaking"
                    if audio.connection.is_playing()
                    else "processing"
                    if task
                    else "listening"
                )
                instant = time.monotonic()
                try:
                    stamp, pcm = audio.capture.get_nowait()
                except queue.Empty:
                    stamp, pcm = None, None
                if pcm and instant - stamp < 0.45:
                    mono = (
                        np.frombuffer(pcm, dtype="<i2")
                        .reshape(-1, 2)
                        .mean(axis=1)
                        .astype("<i2")
                    )
                    samples = mono.astype(np.float32) / 32768
                    voiced = bool(
                        np.sqrt(np.mean(samples * samples)) >= self.settings.energy
                        and vad.is_speech(mono.tobytes(), 48000)
                    )
                    if voiced:
                        last_activity = instant
                        if speculative:
                            speculative.cancel()
                            await reap(speculative)
                            speculative = None
                    if utterance.push(mono.tobytes(), voiced, stamp):
                        began = time.monotonic()
                        audio.interrupt()
                        if task:
                            log(
                                "voice.interruption",
                                stop_ms=round((time.monotonic() - began) * 1000),
                            )
                            task.cancel()
                            await reap(task)
                            task = None
                        utterance_ref = f"voice:{session}:{uuid.uuid4().hex}"
                endpoint = utterance.endpoint(instant)
                if endpoint:
                    raw, last = endpoint
                    log(
                        "voice.endpoint",
                        ref=utterance_ref,
                        endpoint_ms=round((instant - last) * 1000),
                        speculative=bool(speculative),
                    )
                    recognition = speculative or asyncio.create_task(
                        self.recognize(raw, utterance_ref)
                    )
                    task = asyncio.create_task(
                        self.process_turn(workers, audio, recognition, utterance_ref)
                    )
                    speculative = None
                elif not speculative and utterance.speculative_endpoint(instant):
                    speculative = asyncio.create_task(
                        self.recognize(b"".join(utterance.frames), utterance_ref)
                    )
                if task:
                    last_activity = instant
                if instant - last_activity >= self.settings.inactivity:
                    return "inactivity"
                if not pcm:
                    await asyncio.sleep(0.01)
            return audio.closure or (
                "reader_stopped" if reader.done() else "disconnected"
            )
        finally:
            if speculative:
                speculative.cancel()
                await reap(speculative)
            if task:
                audio.interrupt()
                task.cancel()
                await reap(task)

    async def recognize(self, raw, ref):
        import numpy as np

        began = time.monotonic()
        samples = self.recognition_pcm(
            np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768, 48000
        )
        prepared = time.monotonic()
        result = await self.infer(self.speech.transcribe, samples)
        log(
            "voice.asr",
            ref=ref,
            preprocess_ms=round((prepared - began) * 1000),
            elapsed_ms=round((time.monotonic() - prepared) * 1000),
        )
        return result

    async def process_turn(self, workers, audio, recognition, ref):
        try:
            await turn(self.pool, workers, audio, recognition, ref, coordinated=True)
        finally:
            recognition.cancel()
            await reap(recognition)
