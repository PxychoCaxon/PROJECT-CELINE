"""Host microphone and headphone diagnostic for an isolated development database."""

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from functools import partial
import os
import queue
import time
import uuid

import aiohttp

from .bridge import ids
from .db import log, open_pool
from .engine import Engine
from .language import Character, Language
from .speech import Speech
from .speech_turns import CACHED_ACKNOWLEDGMENT, reap, segments, turn
from .workers import DeliveryError, Workers
from .world import World


class Audio:
    input_frames = Speech.input_rate // 50
    output_frames = Speech.output_rate // 50
    output_bytes = output_frames * 2

    def __init__(self, speaker, channel, speech, executor, energy_threshold):
        self.scope = speaker, channel
        self.speech, self.executor = speech, executor
        self.threshold = energy_threshold
        self.capture = queue.Queue(maxsize=25)
        self.playout = queue.Queue(maxsize=16)
        self.generation = 0
        self.last_dac = 0.0
        self.first_dac = None
        self.output = None
        self.input = None
        self.closed = False
        self.cached_acknowledgment = None

    def allowed(self, row):
        return not row["guild"] and (row["author"], row["channel"]) == self.scope

    async def run_model(self, method, value):
        return await asyncio.get_running_loop().run_in_executor(self.executor, method, value)

    def input_callback(self, raw, frames, timing, status):
        end = time.monotonic() - max(0, timing.currentTime - timing.inputBufferAdcTime) + frames / Speech.input_rate
        try:
            self.capture.put_nowait((bytes(raw), bool(status.input_overflow), end))
        except queue.Full:
            with suppress(queue.Empty):
                self.capture.get_nowait()
            with suppress(queue.Full):
                self.capture.put_nowait((bytes(raw), True, end))

    def output_callback(self, raw, frames, timing, status):
        if len(raw) == self.output_bytes:
            try:
                generation, frame = self.playout.get_nowait()
            except queue.Empty:
                pass
            else:
                if generation == self.generation:
                    raw[:] = frame
                    if self.first_dac is None:
                        self.first_dac = time.monotonic() + max(0.0, timing.outputBufferDacTime - timing.currentTime)
                    self.last_dac = timing.outputBufferDacTime + frames / Speech.output_rate
                    return
        raw[:] = bytes(len(raw))

    def interrupt(self):
        self.generation += 1
        while True:
            try:
                self.playout.get_nowait()
            except queue.Empty:
                return

    async def deliver(self, row, body, nonce, *, split_long=True):
        import numpy as np

        generation = self.generation
        self.first_dac = None
        chunks = iter(segments(body, split_long))
        cached = self.approved_cached_acknowledgment(row, body)
        pending = asyncio.create_task(self.synthesize_clause(next(chunks), cached))
        started = time.monotonic()
        first_frame = None
        try:
            while pending is not None:
                samples = await pending
                following = next(chunks, None)
                pending = (asyncio.create_task(self.run_model(self.speech.synthesize, following))
                           if following else None)
                pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
                for offset in range(0, len(pcm), self.output_bytes):
                    frame = pcm[offset:offset + self.output_bytes].ljust(self.output_bytes, b"\0")
                    while True:
                        if generation != self.generation or self.closed or not self.output.active:
                            raise DeliveryError("voice_interrupted")
                        try:
                            self.playout.put_nowait((generation, frame))
                            if first_frame is None:
                                first_frame = time.monotonic()
                            break
                        except queue.Full:
                            await asyncio.sleep(0.005)
            while (not self.playout.empty() or self.last_dac > self.output.time):
                if generation != self.generation or self.closed or not self.output.active:
                    raise DeliveryError("voice_interrupted")
                await asyncio.sleep(0.005)
            if generation != self.generation or first_frame is None:
                raise DeliveryError("voice_interrupted")
            log("voice.playout", first_frame_ms=round((first_frame - started) * 1000),
                cached_acknowledgment=cached is not None,
                estimated_first_dac_ms=round((self.first_dac - started) * 1000) if self.first_dac else None,
                drained_ms=round((time.monotonic() - started) * 1000))
            return "voice:" + nonce
        finally:
            if pending is not None:
                pending.cancel()

    def approved_cached_acknowledgment(self, row, body):
        if row and row["decision"] == "ACKNOWLEDGE" and body.strip().casefold() == CACHED_ACKNOWLEDGMENT:
            if not row.get("intention_id") and not row.get("continuation_url"):
                return self.cached_acknowledgment
        return None

    async def synthesize_clause(self, clause, cached):
        if cached is not None:
            return cached
        return await self.run_model(self.speech.synthesize, clause)

    async def utterances(self, on_speech):
        import numpy as np

        frames, quiet, active = [], 0, 0
        pre_roll = []
        pending = None
        last_speech = None
        try:
            while not self.closed:
                if not self.input.active or not self.output.active:
                    raise RuntimeError("Audio device disconnected")
                try:
                    raw, overflow, frame_end = self.capture.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.005)
                    continue
                if overflow:
                    if pending:
                        pending.cancel()
                        pending = None
                    frames, pre_roll, quiet, active = [], [], 0, 0
                    continue
                samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768
                speech = float(np.sqrt(np.mean(samples * samples))) >= self.threshold
                if speech:
                    last_speech = frame_end
                if not frames:
                    pre_roll = [*pre_roll[-9:], samples]
                    active = active + 1 if speech else 0
                    if active >= 6:
                        on_speech()
                        frames, pre_roll = pre_roll, []
                    continue
                frames.append(samples)
                quiet = 0 if speech else quiet + 1
                if speech and pending:
                    pending.cancel()
                    await reap(pending)
                    pending = None
                if quiet == 11:
                    pending = asyncio.create_task(self.run_model(self.speech.transcribe, np.concatenate(frames)))
                if quiet >= 22 or len(frames) >= 750:
                    log("voice.endpoint", last_voiced_frame_ms=round((time.monotonic() - last_speech) * 1000),
                        forced_limit=len(frames) >= 750)
                    recognition = pending or asyncio.create_task(
                        self.run_model(self.speech.transcribe, np.concatenate(frames))
                    )
                    pending = None
                    yield recognition
                    frames, quiet, active = [], 0, 0
        finally:
            if pending:
                pending.cancel()
                await reap(pending)


async def call(args):
    import sounddevice as sd

    if args.author not in ids(os.getenv("CELINE_ALLOWED_USER_ID", "")):
        raise SystemExit("The participant is outside the configured allowlist")
    if os.getenv("CELINE_DM_ENABLED", "true").lower() != "true":
        raise SystemExit("Direct communication is disabled")
    authorized = ids(os.getenv("CELINE_ALLOWED_DM_CHANNEL_ID", ""))
    if not args.channel.isascii() or not args.channel.isdecimal() or (authorized and args.channel not in authorized):
        raise SystemExit("The channel is outside the configured allowlist")
    pool = await open_pool()
    async with pool, aiohttp.ClientSession() as http, pool.acquire() as leader:
        if not await leader.fetchval(
            """SELECT EXISTS(SELECT FROM inbound WHERE author=$1 AND channel=$2
            AND guild IS NULL AND id NOT LIKE 'voice:%')""", args.author, args.channel,
        ):
            raise SystemExit("Voice requires a previously authorized Discord DM conversation")
        if not await leader.fetchval("SELECT pg_try_advisory_lock(797018)"):
            raise SystemExit("Another local voice call is already active")
        world, card = World(), Character()
        language = Language.from_env(http, card, world)
        language.pool = pool
        language.stream_wording = True
        session = uuid.uuid4().hex
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="celine-speech") as executor:
            initialize = partial(
                Speech, compute=args.compute, steps=args.steps, device_index=args.cuda_device,
                design=os.getenv("CELINE_VOICE_DESIGN", "female, low pitch"),
                reference=os.getenv("CELINE_VOICE_REFERENCE") or None,
                reference_text=os.getenv("CELINE_VOICE_REFERENCE_TEXT") or None,
            )
            speech = await asyncio.get_running_loop().run_in_executor(executor, initialize)
            audio = Audio(args.author, args.channel, speech, executor, args.energy_threshold)
            audio.cached_acknowledgment = await audio.run_model(speech.synthesize, CACHED_ACKNOWLEDGMENT)
            workers = Workers(pool, Engine(world, card.digest), language, audio, voice_session=session)
            task = None

            def interrupt():
                if task and not task.done():
                    log("voice.turn.interruption_detected")
                audio.interrupt()
                if task and not task.done():
                    task.cancel()

            with (
                sd.RawInputStream(samplerate=Speech.input_rate, channels=1, dtype="int16",
                                  blocksize=Audio.input_frames, callback=audio.input_callback,
                                  device=args.input_device) as audio.input,
                sd.RawOutputStream(samplerate=Speech.output_rate, channels=1, dtype="int16",
                                   blocksize=Audio.output_frames, callback=audio.output_callback,
                                   device=args.output_device) as audio.output,
            ):
                print("Microphone listening. Press Ctrl+C to end the call.", flush=True)
                try:
                    async with asyncio.timeout(args.minutes * 60 if args.minutes else None):
                        async for recognition in audio.utterances(interrupt):
                            if task:
                                await reap(task)
                            ref = f"voice:{session}:{uuid.uuid4().hex}"
                            task = asyncio.create_task(turn(pool, workers, audio, recognition, ref))
                except TimeoutError:
                    print("Call window ended.", flush=True)
                finally:
                    interrupt()
                    audio.closed = True
                    if task:
                        await reap(task)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--author", required=True)
    parser.add_argument("--channel", required=True)
    parser.add_argument("--minutes", type=int, choices=range(1, 16))
    parser.add_argument("--energy-threshold", type=float, default=0.02)
    parser.add_argument("--input-device", type=int)
    parser.add_argument("--output-device", type=int)
    parser.add_argument("--cuda-device", type=int, default=0)
    parser.add_argument("--steps", type=int, choices=range(4, 65), default=16)
    parser.add_argument("--compute", choices=("float16", "int8_float16"), default="int8_float16")
    args = parser.parse_args()
    if not 0 < args.energy_threshold < 1:
        parser.error("--energy-threshold must be between zero and one")
    try:
        asyncio.run(call(args))
    except KeyboardInterrupt:
        print("Call ended.", flush=True)


if __name__ == "__main__":
    main()
