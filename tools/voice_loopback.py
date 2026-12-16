"""Measure real CUDA speech and CELINE's playout queue without opening a microphone."""

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import time
from types import SimpleNamespace

from celine.speech import Speech, TEXT, word_error_rate
from celine.voice import Audio
from celine.workers import DeliveryError


REPLIES = {
    "short": "Maybe. The second measurement changed my mind. What did the first instrument tell you?",
    "long": (
        "The first instrument gave a weak positive, and I would have called it settled yesterday. "
        "Then the second instrument pointed the other way, so I wrote both numbers down. "
        "I'd like one more reading with an independent reference before I decide what it means."
    ),
}


class Sink:
    active = True

    def __init__(self, audio):
        self.audio = audio
        self.frames = []
        self.started = asyncio.Event()

    @property
    def time(self):
        return time.monotonic()

    async def run(self):
        silence = bytes(Audio.output_bytes)
        deadline = time.monotonic()
        while self.active:
            clock = self.time
            frame = bytearray(silence)
            self.audio.output_callback(frame, Audio.output_frames,
                                       SimpleNamespace(currentTime=clock, outputBufferDacTime=clock), None)
            if frame != silence:
                self.frames.append(clock)
                self.started.set()
            deadline += 0.02
            await asyncio.sleep(max(0, deadline - time.monotonic()))


async def playout(audio, response, split_long):
    sink = audio.output = Sink(audio)
    player = asyncio.create_task(sink.run())
    began = time.monotonic()
    try:
        await audio.deliver(None, response, "loopback", split_long=split_long)
    finally:
        sink.active = False
        await player
    return {
        "first_frame_ms": round((sink.frames[0] - began) * 1000),
        "max_spacing_ms": round(max((b - a for a, b in zip(sink.frames, sink.frames[1:])), default=0) * 1000),
    }


async def measure(runs):
    import numpy as np
    from scipy.signal import resample_poly

    with ThreadPoolExecutor(max_workers=1) as executor:
        loop = asyncio.get_running_loop()
        speech = await loop.run_in_executor(executor, Speech)
        audio = Audio("fixture", "fixture", speech, executor, 0.02)
        waveform = await audio.run_model(speech.synthesize, TEXT)
        samples = np.asarray(resample_poly(waveform, 2, 3), dtype=np.float32)
        recognized = await audio.run_model(speech.transcribe, samples)
        if not recognized:
            raise RuntimeError("Recognition returned no transcript")
        results = {}
        for category, response in REPLIES.items():
            baseline, adaptive = [], []
            for _ in range(runs):
                baseline.append(await playout(audio, response, False))
                adaptive.append(await playout(audio, response, True))
            results[category] = {"whole_response": baseline, "adaptive": adaptive}

        sink = audio.output = Sink(audio)
        player = asyncio.create_task(sink.run())
        playing = asyncio.create_task(audio.deliver(None, REPLIES["long"], "interruption"))
        await asyncio.wait_for(sink.started.wait(), timeout=15)
        cutoff = time.monotonic()
        audio.interrupt()
        try:
            await playing
        except DeliveryError as interrupted:
            if interrupted.kind != "voice_interrupted":
                raise
        else:
            raise RuntimeError("Interrupted speech was marked as fully delivered")
        finally:
            await asyncio.sleep(0.1)
            sink.active = False
            await player
        stale = sum(frame_time >= cutoff for frame_time in sink.frames)
        if stale:
            raise RuntimeError("The playout queue emitted audio after interruption")
        return {
            "measurement_boundary": "PCM consumed by a paced software sink",
            "scenarios": results,
            "post_interrupt_frames": stale,
            "synthetic_word_error_rate": word_error_rate(TEXT, recognized),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, choices=range(1, 21), default=5)
    print(json.dumps(asyncio.run(measure(parser.parse_args().runs)), indent=2))
