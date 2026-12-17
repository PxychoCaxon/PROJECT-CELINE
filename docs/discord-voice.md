# Discord voice operator guide

**Scope:** optional local CUDA speech, private Discord voice and operational acceptance. Text-only CELINE does not need CUDA or voice checkpoints. Preserve the database mode, Compose project name, existing volume names and any selected override files when following commands in this guide. A bare `docker compose` command assumes the correct `COMPOSE_FILE` list is already configured in `.env`.

## Configure the gateway

1. Complete the [base setup](../OPERATIONS.md#first-time-installation) for the bot, PostgreSQL,
   and dialogue provider. Enable DMs and include the participant in
   `CELINE_ALLOWED_USER_ID`. If the DM channel allowlist is set, include that
   participant's existing DM channel.
2. Add the bot to the server and create a private, ordinary voice channel. Grant
   **View Channel**, **Connect**, and **Speak** to the bot. Restrict channel
   access to the participant and bot. Enable outbound Discord gateway and voice
   WebSocket connections plus UDP voice traffic. The gateway requests the Guilds
   and Guild Voice States intents when voice is enabled. Voice uses those
   standard intents. If you also enable guild text, follow the existing Message
   Content intent setup.
3. Enable NVIDIA GPU access. On Linux, install the NVIDIA driver and
   NVIDIA Container Toolkit and configure Docker for it. On Windows, use
   Docker Desktop with the WSL 2 Linux backend and a WSL-capable NVIDIA driver.
   Use Docker Compose 2.30 or newer. The voice image uses the Linux x86-64
   CUDA 12.8 PyTorch distribution, including cuBLAS and cuDNN 9. Allow enough
   disk space for the image and weights and VRAM for both speech models plus
   any local dialogue model. [Docker Compose GPU setup](https://docs.docker.com/compose/how-tos/gpu-support/) · [Docker Desktop GPU setup](https://docs.docker.com/desktop/features/gpu/)
4. Copy the voice channel link from Discord and set the following in `.env`.
   The comma separator makes the Compose file list portable between Windows
   and Linux. See the [.env example](../.env.example) for optional values.

```dotenv
COMPOSE_PATH_SEPARATOR=,
COMPOSE_FILE=docker-compose.yml,compose.voice.yml
CELINE_VOICE_ENABLED=true
CELINE_VOICE_CHANNEL_URL=https://discord.com/channels/GUILD_ID/CHANNEL_ID
CELINE_VOICE_CUDA_DEVICE=0
CELINE_VOICE_COMPUTE=int8_float16
CELINE_VOICE_TTS_STEPS=16
```

The above file list assumes bundled PostgreSQL. For an existing external database, use `COMPOSE_FILE=docker-compose.yml,compose.external-db.yml,compose.voice.yml` with `CELINE_DB_MODE=external`; do not replace the database overlay with the voice overlay.

## Provision checkpoints and start

The pinned OmniVoice weights are CC BY-NC. OmniVoice code is Apache-2.0.
The included Higgs tokenizer has its own Boson Higgs Audio 2 Community License.
The pinned Faster Whisper checkpoint is MIT. Confirm your intended use is
covered by the model terms before downloading. The application image contains
code and runtime libraries. Checkpoints are stored in the separate persistent
Compose volume. [OmniVoice weights](https://huggingface.co/k2-fsa/OmniVoice/tree/3fc979d1cd72492cd679c5ac2611e0d7ac047ba1) · [Higgs tokenizer license](https://huggingface.co/k2-fsa/OmniVoice/blob/3fc979d1cd72492cd679c5ac2611e0d7ac047ba1/audio_tokenizer/LICENSE) · [Faster Whisper weights](https://huggingface.co/SYSTRAN/faster-whisper-small/tree/536b0662742c02347bc0e980a01041f333bce120)

The following commands build the image and provision both revision-pinned,
hash-verified snapshots for authorized noncommercial use.

```sh
docker compose build celine-discord-gateway
docker compose run --rm --no-deps celine-discord-gateway python -m celine.speech download --direct --accept-noncommercial-weights
docker compose up -d
```

Subsequent starts use `docker compose up -d`. CELINE loads and warms both
speech models after connecting to an authorized private call. Expect a
delay before the first spoken reply on each connection. When the call
disconnects, CELINE releases both models and the idle PyTorch GPU cache.
The checkpoints stay on the persistent volume. The following diagnostic
measures offline synthesis and recognition with the same dependencies. Run
it between calls if the GPU cannot fit two copies of the models.

```sh
docker compose run --rm --no-deps celine-discord-gateway python -m celine.speech doctor --runs 5 --steps 16 --compute int8_float16 --device 0
```

If the gateway reports `No module named 'voice_recv_dave'`, check its image with
`docker compose ps celine-discord-gateway`. The voice overlay uses
`celine-world:voice` and installs that module. Keep both Compose settings above
in `.env` so future rebuilds continue to use the voice image. To explicitly
rebuild and recreate just the gateway with the overlay, run:

```sh
docker compose up -d --build celine-discord-gateway
docker compose exec celine-discord-gateway python -c "import voice_recv_dave"
```

Choose a default synthesized design with `CELINE_VOICE_DESIGN`. An optional
authorized WAV or FLAC reference can be mounted read-only into the container
or copied to the voice volume. Set `CELINE_VOICE_REFERENCE` to its container
path and `CELINE_VOICE_REFERENCE_TEXT` to its matching transcript. Both are
required for a custom reference. `CELINE_VOICE_CUDA_DEVICE` is indexed
within the container's visible GPUs. A bad index or CUDA initialization failure
fails the current call while the text gateway can keep running.

## Use and observe voice

Send a DM such as “I’d rather explain this over a call” and enter the configured
voice channel. A request waits for the authorized participant to enter a
private channel and for the simulated schedule to permit the call. Autonomous
invitations are sent through an existing eligible social intention. Their DM
contains the configured channel URL. Celine continues with the stored purpose
of the invitation when she joins.

Ask Celine to disconnect in voice or DM, or leave the channel. The connection
also ends on inactivity or if the schedule requires her to leave.
`CELINE_VOICE_WAIT_SECONDS` controls how long requests can wait (default 900 seconds). An autonomous
invitation can expire earlier under its originating intention.
`CELINE_VOICE_INACTIVITY_SECONDS` controls conversational inactivity (default 180 seconds).
`CELINE_VOICE_ENERGY_THRESHOLD` (default 0.012) sets the minimum RMS before WebRTC VAD recognizes
a frame as active. Discord packet loss, codec buffering, echo, and client
voice-activation settings can affect capture. Headphones help avoid audible
playback being picked up by the participant's microphone.

The runtime supports one private conversation in the configured server voice
channel. It closes or withholds audio when Discord reports other occupants.
Stage channels, private/group Discord calls, moving between channels, and
multi-speaker conversations are outside the supported deployment.

Recognized text uses the same DM scope, evidence, correction rules, retention
settings, and participant deletion command as text. No raw conversation audio
is stored by CELINE. Recognized text and recalled information can be sent to the
configured dialogue or embedding provider. Use a local provider if that text
must stay on the deployment. Discord carries the encrypted voice media between
clients and keeps its own service records.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Voice shows disabled or unavailable | Check the two Compose file settings, enablement flag, and the `voice` object at `http://127.0.0.1:8971/health`. |
| Celine cannot join | Verify the URL identifies an ordinary voice channel in the bot's server, channel permissions, UDP connectivity, and that the channel contains only the authorized participant. |
| Join remains pending | Check the invitation expiry, the participant's actual voice channel, and current activity or competing commitment in `celine.admin inspect`. |
| CUDA initialization or missing-model error | Verify GPU visibility, available VRAM, persistent volume provisioning, and the selected CUDA device. Run the speech doctor in the voice image. |
| Connected with no audible response | Verify the bot is neither server-muted nor deafened, look for `voice.dave.ready`, then check `voice.endpoint`, `voice.recognized`, and `voice.playout`. Start with normal microphone gain and the default threshold. |

```sh
docker compose logs celine-discord-gateway
docker compose exec celine-discord-gateway python -m celine.admin inspect
```

## Live Discord acceptance test

Use a test bot, a dedicated private voice channel, and a disposable database.
Run the CUDA doctor first, then start the gateway.

1. Tell Celine in DM a disposable fact. Ask in natural language to continue
   over a call. Confirm she waits while the channel is empty, joins when you
   enter, and carries the DM topic into her opening. Confirm that the logs
   contain `voice.dave.ready` with a positive protocol version.
2. Ask aloud for the DM fact. Hear an appropriate response in Discord. Check
   the endpoint, recognition, and playout logs for that turn. The bot must
   receive and send intelligible encrypted audio in the same call.
3. Tell Celine a new disposable fact verbally, let the turn finish, and
   interrupt a subsequent long answer with a new utterance. Verify that
   playback stops and the interrupted outbox row is `uncertain` if sending had
   started. Send a DM while the call is active to verify the text route remains
   usable. A fully transmitted row tracks local UDP playout; it cannot attest
   that a participant heard it.
4. Ask her to leave, then repeat the call and disconnect from Discord yourself.
   Repeat with a second test user allowed into the channel to verify that a
   populated channel never receives private playback. Repeat with a voice
   network interruption and watch for bounded retries and no stale playback.
5. Restart with `docker compose restart celine-discord-gateway`. Ask in DM
   about the fact given verbally. Open another voice session and test recall
   again. An old connected session should be ended in the ledger.
6. With proactive outreach enabled, observe an existing evidence-backed
   social intention select voice. Confirm the DM links to the configured
   channel and the spoken opening addresses her actual purpose. If cognition
   judges text the right medium, allow the normal text path; the runtime
   never forces a voice invitation for this test.

For end-to-end measurements, record the GPU, model settings, local dialogue
model load, network conditions, and a timing capture at the Discord client
with participant authorization. Compare speech end to first audible reply
and interruption onset to audible cutoff. The server logs use turn IDs for
endpoint and resampling, recognition, retrieval, cognition, and local
playout. The model client logs generation and wording validation durations.
The first PCM frame corresponds to local playout start. Discord network and
client jitter-buffer delays require measurement from the receiving client.

## Container benchmark

The offline CUDA doctor ran five sequential synthesis and recognition samples
on an NVIDIA RTX 4070 12 GB with driver 621.01, CUDA 12.8, OmniVoice at 16
steps, and Faster Whisper small at `int8_float16`. The test launched no
dialogue inference. The reference text was recovered in all five samples.

| Stage | p50 | p95 |
| --- | ---: | ---: |
| OmniVoice synthesis | 680 ms | 749 ms |
| Faster Whisper recognition | 214 ms | 271 ms |
| Sequential speech loopback | 903 ms | 987 ms |

This benchmark covers local speech inference. The Discord acceptance test
measures dialogue, transport, and interruption at the receiving client.

The legacy host microphone adapter and software loopback are development
diagnostics. Run them against an isolated development environment. The
container speech doctor is the supported deployment diagnostic.
