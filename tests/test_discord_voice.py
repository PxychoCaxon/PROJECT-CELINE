import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
from importlib.util import find_spec
import sys
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from celine import voice_calls
from celine.db import enqueue, event
from celine.discord_voice import (
    DiscordAudio,
    DiscordVoice,
    FRAME_BYTES,
    PCMSource,
    Utterance,
)
from celine.intentions import form_social
from celine.language import validate
from celine.memory import context
from celine.workers import DeliveryError, Workers
from tests import test_pipeline


SETTINGS = voice_calls.VoiceSettings(345, 678, 0, "int8_float16", 16, 300, 60, 0.02)
TARGET = {"author": "7", "channel": "9", "guild": None}


class SpeechLifetimeTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.runtime = DiscordVoice(SETTINGS, None, None, None)
        self.addCleanup(self.runtime.executor.shutdown)
        self.runtime.client_class = object
        self.runtime.receive_summary = dict
        self.connection = SimpleNamespace(
            _connection=SimpleNamespace(can_encrypt=True), disconnect=AsyncMock(),
        )
        self.channel = SimpleNamespace(connect=AsyncMock(return_value=self.connection))

    async def test_transport_startup_does_not_load_weights(self):
        modules = {
            "voice_recv_dave": SimpleNamespace(install=Mock(), listen=None, summary=None),
            "discord.ext.voice_recv": SimpleNamespace(VoiceRecvClient=object),
        }
        with (
            patch.dict(sys.modules, modules),
            patch("celine.discord_voice.discord.opus.load_opus"),
            patch("celine.discord_voice.Speech") as speech,
        ):
            await self.runtime.initialize()
        speech.assert_not_called()
        self.assertIsNone(self.runtime.speech)
        self.assertEqual(self.runtime.status, "idle")

    async def test_loads_for_each_private_call_and_unloads_on_exit(self):
        for permitted, expected_loads in (([False], 0), ([True, False], 1), ([True, False], 1)):
            audio = SimpleNamespace(permitted=Mock(side_effect=permitted), close=Mock())
            speech = Mock(output_rate=24000)
            with (
                patch("celine.discord_voice.DiscordAudio", return_value=audio),
                patch("celine.discord_voice.Speech", speech),
                patch.object(self.runtime, "recognition_pcm"),
            ):
                result = await self.runtime.converse(self.channel, {"id": "fixture"})
            self.assertEqual(result, "privacy_or_permissions")
            self.assertEqual(speech.call_count, expected_loads)
            self.assertIsNone(self.runtime.speech)
            self.assertIsNone(self.runtime.acknowledgment)

    async def test_cancellation_waits_for_inflight_load_then_unloads(self):
        loop = asyncio.get_running_loop()
        started, finish = asyncio.Event(), Event()

        def load():
            loop.call_soon_threadsafe(started.set)
            if not finish.wait(timeout=3):
                raise TimeoutError()
            self.runtime.speech = object()

        audio = SimpleNamespace(permitted=lambda: True, close=Mock())
        with (
            patch("celine.discord_voice.DiscordAudio", return_value=audio),
            patch.object(self.runtime, "load_speech", load),
        ):
            task = asyncio.create_task(self.runtime.converse(self.channel, {"id": "fixture"}))
            try:
                await asyncio.wait_for(started.wait(), timeout=2)
                task.cancel()
                await asyncio.sleep(0)
                self.assertFalse(task.done())
            finally:
                finish.set()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, timeout=2)
        self.assertIsNone(self.runtime.speech)
        self.connection.disconnect.assert_awaited_once()


class VoiceControlsTest(unittest.TestCase):
    def test_only_canonical_discord_voice_destination(self):
        for bad in (
            "https://other.example/channels/123/456",
            "https://discord.com/channels/@me/4",
            "https://discord.com/channels/123/456?invite=1",
            "https://discord.com/channels/0/2",
        ):
            with (
                self.subTest(bad=bad),
                patch.dict(
                    "os.environ",
                    CELINE_VOICE_ENABLED="true",
                    CELINE_VOICE_CHANNEL_URL=bad,
                ),
                self.assertRaises(ValueError),
            ):
                voice_calls.VoiceSettings.from_env()
        with patch.dict(
            "os.environ",
            CELINE_VOICE_ENABLED="true",
            CELINE_VOICE_CHANNEL_URL=SETTINGS.url + "/",
        ):
            self.assertEqual(voice_calls.VoiceSettings.from_env().url, SETTINGS.url)

    def test_model_proposes_medium_change_with_literal_evidence(self):
        message = "i'd rather explain this over a call"
        proposal, _ = validate(
            {"action": "none", "voice_request": {"action": "join", "quote": message}},
            message,
        )
        self.assertEqual(proposal["voice_request"], "join")
        proposal, _ = validate(
            {
                "action": "none",
                "voice_request": {"action": "join", "quote": "invented"},
            },
            message,
        )
        self.assertNotIn("voice_request", proposal)

    def test_audio_is_attributed_and_bounded_and_playback_stops(self):
        client = SimpleNamespace(
            channel=SimpleNamespace(voice_states={7: None}, id=678),
            stop_playing=lambda: None,
        )
        runtime = SimpleNamespace(
            bridge=SimpleNamespace(user=SimpleNamespace(id=1)), settings=SETTINGS
        )
        audio = DiscordAudio(runtime, client, {**TARGET, "purpose": {}, "id": 1})
        audio.permitted = lambda: audio.open
        pcm = b"\x01" * FRAME_BYTES
        for speaker in (None, SimpleNamespace(id=8), SimpleNamespace(id=1)):
            audio.write(speaker, pcm)
        self.assertTrue(audio.capture.empty())
        for _ in range(40):
            audio.write(SimpleNamespace(id=7), pcm)
        self.assertEqual(audio.capture.qsize(), audio.capture.maxsize)
        source = PCMSource(pcm * 2, audio.permitted)
        self.assertEqual(source.read(), pcm)
        audio.close("participant_left")
        self.assertTrue(audio.capture.empty())
        self.assertEqual(source.read(), b"")
        self.assertEqual(source.offset, FRAME_BYTES)
        self.assertEqual(
            audio.spoken("**hi** [explanation](https://x.y) `code` <@123>"),
            "hi explanation",
        )

    def test_silence_endpoint_works_when_discord_stops_sending_packets(self):
        vad = Utterance()
        for i in range(3):
            self.assertFalse(vad.push(b"ab", True, i * 0.02))
        self.assertTrue(vad.push(b"ab", True, 0.06))
        self.assertFalse(vad.push(b"ab", True, 0.08))
        self.assertIsNone(vad.endpoint(0.55))
        self.assertEqual(vad.endpoint(0.61), (b"ab" * 5, 0.08))
        self.assertIsNone(vad.endpoint(2))

    def test_separate_mic_ticks_do_not_add_up_to_an_utterance(self):
        vad = Utterance()
        for i in range(10):
            self.assertFalse(vad.push(b"ab", True, i * 0.3))
        self.assertIsNone(vad.endpoint(5))


@unittest.skipUnless(
    find_spec("numpy") and find_spec("scipy") and find_spec("webrtcvad"),
    "requires voice image",
)
class AudioPipelineTest(unittest.IsolatedAsyncioTestCase):
    async def test_barge_in_truncates_pcm_and_rejects_completion(self):
        import numpy as np

        started = asyncio.Event()
        active = {}

        def play(source, *, after):
            active.update(source=source, after=after)
            self.assertEqual(len(source.read()), FRAME_BYTES)
            started.set()

        def stop():
            active["after"](None)

        connection = SimpleNamespace(
            channel=SimpleNamespace(id=678), play=play, stop_playing=stop
        )
        runtime = SimpleNamespace(
            settings=SETTINGS, bridge=SimpleNamespace(user=SimpleNamespace(id=1))
        )
        audio = DiscordAudio(runtime, connection, {**TARGET, "purpose": {}, "id": 1})
        audio.permitted = lambda: audio.open
        task = asyncio.create_task(audio.play(np.full(4800, 0.1, dtype=np.float32), 0))
        await asyncio.wait_for(started.wait(), timeout=3)
        audio.interrupt()
        with self.assertRaises(DeliveryError) as failure:
            await task
        self.assertEqual(failure.exception.kind, "voice_interrupted")
        self.assertEqual(active["source"].read(), b"")

    async def test_discord_pcm_reaches_recognition_and_speech_reaches_playout(self):
        import numpy as np

        reader = asyncio.get_running_loop().create_future()
        heard = []
        outgoing = bytearray()

        def play(source, *, after):
            while frame := source.read():
                outgoing.extend(frame)
            after(None)

        connection = SimpleNamespace(
            channel=SimpleNamespace(id=678),
            stop_playing=lambda: None,
            play=play,
            is_playing=lambda: False,
            is_connected=lambda: True,
        )
        runtime = DiscordVoice(SETTINGS, None, None, None)
        self.addCleanup(runtime.executor.shutdown)
        runtime.bridge = SimpleNamespace(user=SimpleNamespace(id=1))
        audio = DiscordAudio(runtime, connection, {**TARGET, "purpose": {}, "id": 1})
        audio.permitted = lambda: audio.open

        def transcribe(samples):
            heard.append(samples)
            return "recognized voice"

        async def use_transcript(workers, audio, recognition, ref):
            self.assertEqual(await recognition, "recognized voice")
            reader.set_result("test complete")

        runtime.speech = SimpleNamespace(
            transcribe=transcribe,
            synthesize=lambda text: np.full(480, 0.1, dtype=np.float32),
        )
        runtime.process_turn = use_transcript
        pcm = np.full(1920, 5000, dtype="<i2").tobytes()
        for _ in range(7):
            audio.write(SimpleNamespace(id=7), pcm)
        with patch(
            "webrtcvad.Vad", return_value=SimpleNamespace(is_speech=lambda *args: True)
        ):
            await asyncio.wait_for(
                runtime.capture(audio, None, None, reader, "test"), timeout=3
            )
        self.assertEqual(len(heard), 1)
        self.assertEqual(len(heard[0]), 7 * 320)
        receipt = await audio.deliver(
            {"decision": "REPLY", "ref": "voice:test:reply"}, "hello.", "sample"
        )
        self.assertEqual(receipt, "voice:sample")
        self.assertEqual(len(outgoing), FRAME_BYTES)
        self.assertNotEqual(outgoing, bytes(FRAME_BYTES))


class VoiceDatabaseTest(test_pipeline.DatabaseCase):
    async def test_private_connection_is_verified_before_opening_and_rejoins(self):
        await self.ensure_available()
        runtime = DiscordVoice(SETTINGS, test_pipeline.scoped_pool(self.c), self.e, self.model)
        self.addCleanup(runtime.executor.shutdown)
        runtime.bridge = SimpleNamespace(is_ready=lambda: True, allowed=self.transport.allowed,
                                         user=SimpleNamespace(id=1))
        bot = SimpleNamespace(deaf=False, mute=False, self_deaf=False, self_mute=False)
        channel = SimpleNamespace(id=SETTINGS.channel, voice_states={1:bot, 7:None})
        connection = SimpleNamespace(channel=channel, is_connected=lambda: True,
                                     _connection=SimpleNamespace(can_encrypt=True, dave_protocol_version=1),
                                     disconnect=AsyncMock(), stop_playing=Mock())
        channel.connect = AsyncMock(return_value=connection)
        runtime.channel = lambda: channel
        runtime.client_class = object
        runtime.voice_recv = SimpleNamespace(AudioSink=object)
        runtime.listen_receive = AsyncMock()
        runtime.receive_summary = dict
        runtime.opening = AsyncMock()
        runtime.infer = AsyncMock()
        ready = asyncio.Event()

        async def capture(*args):
            ready.set()
            await asyncio.Event().wait()
        runtime.capture = capture
        with patch("celine.discord_voice.now", lambda: self.t):
            for attempt in range(2):
                ready.clear()
                origin = await event(self.c, self.t, "test.voice")
                await voice_calls.create(self.c, SETTINGS, TARGET, origin, {}, self.t)
                await runtime.tick()
                await asyncio.wait_for(ready.wait(), 2)
                self.assertTrue(runtime.audio.permitted())
                await runtime.tick()
                call = await voice_calls.current(self.c)
                self.assertEqual((call["state"], call["detail"], call["opened"]), ("connected","dave_ready",True))
                self.assertEqual(channel.connect.await_count, attempt + 1)
                await runtime.request(self.c, TARGET, {"voice_request":"leave"}, {}, origin, self.t)
                await runtime.tick()
                self.assertEqual(connection.disconnect.await_count, attempt + 1)
                self.assertIsNone(await voice_calls.current(self.c))

    async def test_confirmed_request_transport_and_terminal_failure(self):
        from celine.language import Language, Character
        await self.ensure_available()
        language = Language(None, "http://unused", "koboldcpp/fixture", Character(), self.world, 5)
        language.ask = AsyncMock(side_effect=[{"action":"none","facts":[]}, {"valid":True}])
        self.worker.language = language
        runtime = DiscordVoice(SETTINGS, test_pipeline.scoped_pool(self.c), self.e, language)
        self.addCleanup(runtime.executor.shutdown)
        self.worker.voice = runtime
        runtime.status = "idle"
        runtime.bridge = SimpleNamespace(is_ready=lambda: True, allowed=self.transport.allowed,
                                         user=SimpleNamespace(id=1))
        channel = SimpleNamespace(voice_states={7:None}, guild=SimpleNamespace(voice_client=None),
                                  connect=AsyncMock(side_effect=TimeoutError()))
        runtime.client_class = type("Client", (), {})
        runtime.channel = lambda: channel
        await self.receive("can you join voice now?")
        await self.process()
        await self.worker.outbox(self.c)
        self.assertEqual(next(iter(self.transport.messages.values()))[1], voice_calls.REQUEST_STATUS["VOICE_WAITING"])
        with patch("celine.discord_voice.now", lambda: self.t):
            await runtime.tick()
            await asyncio.sleep(0)
            await runtime.tick()
            channel.connect.assert_awaited_once()
            self.assertEqual((await voice_calls.current(self.c))["state"], "reconnecting")
            runtime.channel = Mock(side_effect=ValueError("missing Connect permission"))
            await runtime.tick()
        self.assertIsNone(await voice_calls.current(self.c))
        await self.worker.outbox(self.c)
        self.assertEqual(len(self.transport.messages), 2)
        self.assertIn("couldn't", list(self.transport.messages.values())[-1][1])
        self.assertFalse(await self.worker.outbox(self.c))

    async def ensure_available(self):
        while (await self.tick())["kind"] in ("sleep", "session", "check"):
            self.t = (await self.tick())["ends"] + timedelta(seconds=1)

    async def test_participant_request_persists_and_deduplicates(self):
        await self.ensure_available()
        runtime = DiscordVoice(SETTINGS, self.pool, self.e, self.model)
        self.addCleanup(runtime.executor.shutdown)
        runtime.addressable = lambda row: self.transport.allowed(row)
        self.worker.voice = runtime
        for text in (
            "could we discuss that over voice?",
            "i'd rather explain it by speaking",
        ):
            self.model.action = {
                "action": "none",
                "voice_request": "join",
                "voice_evidence": text,
            }
            await self.receive(text)
            await self.process()
        call = await voice_calls.current(self.c)
        self.assertEqual(call["destination"], SETTINGS.url)
        self.assertEqual(call["state"], "waiting")
        self.assertEqual(call["channel"], "9")
        self.assertEqual(
            call["purpose"]["participant_request"], "could we discuss that over voice?"
        )
        self.assertEqual(await self.c.fetchval("SELECT count(*) FROM voice_call"), 1)
        self.model.action = {
            "action": "none",
            "voice_request": "leave",
            "voice_evidence": "leave the call",
        }
        await self.receive("leave the call")
        await self.process()
        self.assertEqual(await self.c.fetchval("SELECT state FROM voice_call"), "ended")

    async def test_grounded_invitation_and_opening_retain_the_intention(self):
        await self.ensure_available()
        await self.c.execute("UPDATE activity SET kind='rest' WHERE status='active'")
        origin = await event(self.c, self.t, "experience.fixture")
        exp = await self.c.fetchval(
            """INSERT INTO experience(identity,origin,kind,occurred_at,facts,outcome,evidence_refs)
            VALUES('voice-fixture',$1,'fixture',$2,'{"source":"measurement"}','{"finding":"the second reading drifted"}',
            ARRAY[$1::bigint]) RETURNING id""",
            origin,
            self.t,
        )
        motive = (
            "I want her perspective on the second reading before I interpret the drift."
        )
        intention = await form_social(
            self.c,
            origin,
            "SHARE_EXPERIENCE",
            TARGET,
            self.t,
            2,
            0.9,
            motive,
            {"experience": exp},
        )
        await enqueue(
            self.c,
            "share-voice",
            TARGET,
            "social",
            str(exp),
            self.t,
            self.t + timedelta(hours=2),
        )
        await self.c.execute(
            "UPDATE outbox SET origin=$1,intention_id=$2 WHERE id='share-voice'",
            origin,
            intention,
        )
        self.worker.voice = SimpleNamespace(
            settings=SETTINGS,
            addressable=self.transport.allowed,
            participant_present=lambda author: False,
            can_invite=lambda row, destination: destination == SETTINGS.url,
        )

        async def choose(prompt, data, **kwargs):
            self.assertIn("text", data["opportunities"])
            self.assertIn("cost", data["opportunities"]["voice"])
            return {
                "selected_candidate": "voice",
                "motivation": "Comparing interpretations benefits from dialogue.",
                "confidence": 0.9,
                "evidence_refs": [origin],
            }

        self.model.ask = choose
        await self.worker.dispatch(self.c)
        call = await voice_calls.current(self.c)
        self.assertEqual(call["state"], "waiting")
        self.assertEqual(call["purpose"]["intention"]["motivation"], motive)
        self.assertEqual(
            next(iter(self.transport.messages.values()))[1], "here.\n\n" + SETTINGS.url
        )
        self.transport.purpose = call["purpose"]
        voice = Workers(
            self.pool,
            self.e,
            self.model,
            self.transport,
            lambda: self.t,
            voice_session="call",
        )
        key = "voice:call:opening"
        await enqueue(
            self.c,
            key,
            TARGET,
            "voice_opening",
            key,
            self.t,
            self.t + timedelta(minutes=1),
        )
        await voice.dispatch(self.c)
        _, rendered = self.model.generated[-1]
        self.assertEqual(
            rendered["voice_opening"]["experience"]["outcome"]["finding"],
            "the second reading drifted",
        )
        self.assertFalse(
            await self.c.fetchval("SELECT EXISTS(SELECT FROM inbound WHERE id=$1)", key)
        )
        message = {
            **TARGET,
            "id": "voice:call:followup",
            "body": "what was it you wanted to discuss?",
            "at": self.t,
        }
        async with self.c.transaction():
            await self.e.receive(self.c, message, self.t, spoken=True)
        await voice.inbox(self.c)
        await voice.dispatch(self.c)
        _, rendered = self.model.generated[-1]
        self.assertEqual(
            rendered["voice_call_context"]["intention"]["motivation"], motive
        )

    async def test_supervisor_waits_for_private_presence_and_handles_disconnect(self):
        await self.ensure_available()
        origin = await event(self.c, self.t, "test.voice")
        await voice_calls.create(self.c, SETTINGS, TARGET, origin, {}, self.t)
        channel = SimpleNamespace(voice_states={7: None, 8: None})
        attempt = asyncio.Event()

        @asynccontextmanager
        async def connection():
            yield self.c

        runtime = DiscordVoice(
            SETTINGS, SimpleNamespace(acquire=connection), self.e, self.model
        )
        self.addCleanup(runtime.executor.shutdown)
        runtime.bridge = SimpleNamespace(
            is_ready=lambda: True,
            allowed=self.transport.allowed,
            user=SimpleNamespace(id=1),
        )
        runtime.channel = lambda: channel

        async def converse(dest, call):
            self.assertIs(dest, channel)
            self.assertEqual(call["destination"], SETTINGS.url)
            attempt.set()
            return "disconnected"

        runtime.converse = converse
        with patch("celine.discord_voice.now", lambda: self.t):
            await runtime.tick()
            self.assertFalse(attempt.is_set())
            channel.voice_states.pop(8)
            await runtime.tick()
            await asyncio.wait_for(attempt.wait(), timeout=1)
            await runtime.tick()
            self.assertEqual(
                (await voice_calls.current(self.c))["state"], "reconnecting"
            )
            channel.voice_states.clear()
            await runtime.tick()
            self.assertIsNone(await voice_calls.current(self.c))
        self.assertEqual(
            await self.c.fetchval("SELECT detail FROM voice_call"), "participant_left"
        )

    async def test_cross_medium_memory_and_interrupted_delivery(self):
        await self.ensure_available()
        await self.receive("i prefer green tea")
        self.model.facts = [("tea", "i prefer green tea", 0.99)]
        await self.process()
        first = Workers(
            self.pool,
            self.e,
            self.model,
            self.transport,
            lambda: self.t,
            voice_session="first",
        )
        msg = {
            **TARGET,
            "id": "voice:first:sample",
            "body": "i prefer blue mugs",
            "at": self.t,
        }
        self.model.facts = [("mugs", msg["body"], 0.99)]
        async with self.c.transaction():
            await self.e.receive(self.c, msg, self.t, spoken=True)
        await first.inbox(self.c)

        async def interrupted(*args):
            raise DeliveryError("voice_interrupted")

        with patch.object(self.transport, "deliver", interrupted):
            await first.dispatch(self.c)
        self.assertEqual(
            await self.c.fetchval("SELECT state FROM outbox WHERE ref=$1", msg["id"]),
            "uncertain",
        )
        for question, fact in (
            ("which tea?", "i prefer green tea"),
            ("which mugs?", msg["body"]),
        ):
            snapshot = await context(
                self.c, self.world, {**TARGET, "body": question}, self.t
            )
            self.assertIn(fact, {r["fact"] for r in snapshot["reported_facts"]})
            self.assertNotIn("celine", [row["role"] for row in snapshot["history"]])

    async def test_restart_keeps_waiting_requests_and_retires_active_audio(self):
        origin = await event(self.c, self.t, "test.voice")
        call = await voice_calls.create(self.c, SETTINGS, TARGET, origin, {}, self.t)
        key = "voice:old:opening"
        await enqueue(
            self.c,
            key,
            TARGET,
            "voice_opening",
            key,
            self.t,
            self.t + timedelta(minutes=1),
        )
        await self.c.execute("UPDATE outbox SET state='sending' WHERE id=$1", key)
        async with self.c.transaction():
            await voice_calls.recover(self.c, SETTINGS, self.t)
        self.assertEqual((await voice_calls.current(self.c))["id"], call["id"])
        self.assertEqual(
            await self.c.fetchval("SELECT state FROM outbox WHERE id=$1", key),
            "uncertain",
        )
        async with self.c.transaction():
            await voice_calls.transition(self.c, call, "connected", "test", self.t)
            await voice_calls.recover(self.c, SETTINGS, self.t)
        self.assertIsNone(await voice_calls.current(self.c))
        self.assertEqual(
            await self.c.fetchval("SELECT detail FROM voice_call"),
            "application_restarted",
        )
