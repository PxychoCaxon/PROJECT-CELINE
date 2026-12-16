import unittest
from types import SimpleNamespace

from celine.language import InvalidModelOutput, Language
from celine.speech import word_error_rate
from celine.voice import Audio, segments
from celine.workers import Workers
from tests import test_pipeline


class VoiceProtocolTest(unittest.IsolatedAsyncioTestCase):
    async def test_stream_completion_and_truncation(self):
        async def stream(done):
            yield b'data: {"choices":[{"delta":{"content":"maybe. "}}]}\n'
            yield b'data: {"choices":[{"delta":{"content":"try the second one."}}]}\n'
            if done:
                yield b'data: [DONE]\n'

        reply = await Language.collect_wording(stream(True))
        self.assertEqual(reply["choices"][0]["message"]["content"], "maybe. try the second one.")
        with self.assertRaises(InvalidModelOutput):
            await Language.collect_wording(stream(False))

    async def test_interrupt_flushes_frames_and_controls_are_removed(self):
        audio = Audio("7", "9", None, None, 0.02)
        timing = SimpleNamespace(outputBufferDacTime=10.0, currentTime=9.98)
        pcm = b"\x01" * Audio.output_bytes
        audio.playout.put_nowait((0, pcm))
        output = bytearray(Audio.output_bytes)
        audio.output_callback(output, Audio.output_frames, timing, None)
        self.assertEqual(output, pcm)
        audio.playout.put_nowait((0, pcm))
        audio.interrupt()
        audio.output_callback(output, Audio.output_frames, timing, None)
        self.assertEqual(output, bytearray(Audio.output_bytes))
        self.assertEqual(segments("well. [laughter] i checked."), ["well. i checked."])
        longer = ("the first instrument and the second instrument gave different readings. " * 3).strip()
        self.assertEqual(len(segments(longer)), 3)
        self.assertEqual(word_error_rate("I am here.", "I was here!"), 1 / 3)
        audio.cached_acknowledgment = pcm
        self.assertEqual(audio.approved_cached_acknowledgment({"decision": "ACKNOWLEDGE"}, "mm."), pcm)
        self.assertIsNone(audio.approved_cached_acknowledgment({"decision": "REPLY"}, "mm."))
        self.assertIsNone(audio.approved_cached_acknowledgment({"decision": "ACKNOWLEDGE"}, "mm. tell me more."))


class VoiceRoutingTest(test_pipeline.DatabaseCase):
    async def test_spoken_turn_is_never_picked_up_by_text_workers(self):
        while (await self.tick())["kind"] in ("sleep", "session", "check"):
            self.t = (await self.tick())["ends"]
        message = {"id": "voice:first:turn", "author": "7", "channel": "9",
                   "guild": None, "body": "hey", "at": self.t}
        async with self.c.transaction():
            await self.e.receive(self.c, message, self.t, spoken=True)
        self.assertFalse(await self.worker.inbox(self.c))
        voice = Workers(self.pool, self.e, self.model, self.transport, lambda: self.t, voice_session="first")
        self.assertTrue(await voice.inbox(self.c))
        self.assertFalse(await self.worker.dispatch(self.c))
        self.assertTrue(await voice.dispatch(self.c))
        self.assertEqual(await self.c.fetchval("SELECT state FROM outbox WHERE ref=$1", message["id"]), "sent")
        self.assertTrue(await self.c.fetchval("SELECT EXISTS(SELECT FROM event WHERE kind='voice.turn.played')"))
