# Project Celine — Installation and operations

**Start here for installation and maintenance.** For exact settings and defaults, use the [configuration reference](config/README.md); for provider credentials and spend limits, use [inference](docs/inference.md). The [cognitive runtime](docs/cognition.md) explains learning and autonomy, the [operator guide](docs/operator-guide.md) covers the read-only Observatory, and the [voice guide](docs/discord-voice.md) covers optional CUDA voice. [Release verification](docs/release-verification.md), [behavioral investigation](docs/behavioral-investigation.md) and [Observatory verification](docs/observatory-verification.md) are historical evidence, not installation steps.

Celine is a fictional character with a daily routine, a memory, and a Discord bot account. She lives in a white research room operated by a research organization. An authorized participant can write to her, arrange a conversation, or ask about her day. If the participant returns tomorrow, Celine has a record of what happened while they were away.

Three parts make that continuity possible. A **scheduler** decides when activities begin and end. **PostgreSQL** records what happened and what Celine agreed to do. A **language model** interprets messages and expresses the recorded circumstances in Celine’s voice. The world advances without a participant message. Reading, reflection and other eligible activities can still make model requests.

[First-time installation](#first-time-installation) · [How a conversation works](#how-a-conversation-works) · [Changing the simulation](#changing-the-simulation) · [Operating the service](#operating-the-service) · [Developer guide](#developer-guide)

[Cognitive runtime and troubleshooting](docs/cognition.md) · [Inference providers](docs/inference.md) · [Configuration manual](config/README.md)

[Subjective state, assessment follow-ups and decision recovery](docs/subjective-state.md)

During an assessment, Celine works from observations, selects a strategy, and submits a response. The recorded outcome can change her strategy on later trials and can prompt the institution to allocate time for a follow-up. These processes continue during participant-absent days. [Action-dependent assessments](docs/cognition.md#action-dependent-assessments) · [Discord voice calls](#discord-voice-calls)

Set `CELINE_VISUAL_ENABLED=true` in `.env` and run `docker compose up -d --build` to enable drawings in Discord. Ask Celine to “draw me a cat,” “sketch a house by a river,” or “chart your recorded assessment scores.” Celine can send a PNG, revise the drawing in conversation, and provide the editable `.excalidraw` file on request. She can also make evidence-linked drawings from readings or assessments and keep them private. [Visual cognition setup and operating guide](docs/cognition.md#visual-cognition)

## An evening with Celine

Suppose Celine is reading at 7:40 PM. You ask whether she can talk tomorrow at 8 PM. The application interprets the invitation, checks her calendar, and reserves the time if she accepts and the interval is free. A confirmation corresponds to a saved appointment. If you say “at eight” and the conversation leaves morning or evening unclear, she can ask you to clarify.

You can close Discord. When the agreed time arrives, the scheduler gives the appointment priority over reading, changes her activity to waiting, and queues an arrival message. Your reply during the window records your attendance. When the window ends, the application checks whether you attended and whether Celine delivered an arrival or reply before marking the conversation fulfilled. Later, she can refer to that meeting even after the original exchange has left her recent chat history.

An appointment can also go differently. A required interface check can take precedence and leave Celine unavailable. In that case the database records the check, the missed meeting, and a follow-up due after the check ends. Those records supply the reason for her later explanation.

## First-time installation

Run the commands below from the repository root. Preserve the database mode, Compose project name, existing volume names and any selected override files when following commands in this guide. A bare `docker compose` command assumes the correct `COMPOSE_FILE` list is already configured in `.env`. You need Docker with Compose 2.30 or newer, a Discord bot account, and either a reachable local inference server or credentials for a supported hosted provider. PostgreSQL 17 and the application run inside Docker. Only optional host-side provisioning and test scripts require Python.

### 1. Choose the database deployment

**New installations:** copy `.env.example` to `.env` and leave `CELINE_DB_MODE=bundled`. No separate PostgreSQL installation, network, password or provisioning command is needed. Compose generates two independent random credentials in project-scoped volumes, starts PostgreSQL on a private network with no published port, initializes a dedicated non-superuser database owner, and waits for authenticated readiness before starting the gateway. The gateway applies its existing checksum-verified migrations. Leave `DATABASE_URL` and `CELINE_DB_NETWORK` unset.

**Existing installations: do not switch to bundled mode without a planned backup and restore.** The explicit mode setting intentionally blocks old configurations rather than silently creating an empty world. To keep the existing database, add the following to your private `.env`:

```dotenv
CELINE_DB_MODE=external
COMPOSE_PATH_SEPARATOR=,
COMPOSE_FILE=docker-compose.yml,compose.external-db.yml
```

For voice, use `COMPOSE_FILE=docker-compose.yml,compose.external-db.yml,compose.voice.yml`. Preserve the original Compose project name, network and database settings. The external overlay disables both bundled services and restores the existing network and login mount.

| External installation | Setup |
| --- | --- |
| Previously provisioned PostgreSQL reachable as `postgres` on `postgres_default` | Keep the existing database and `celine_world_db_login` volume; do not rerun provisioning. |
| New dedicated login on an existing compatible PostgreSQL container | Run `python tools/provision.py --container postgres` once; it refuses to replace existing credentials or a database. |
| Different Docker network or managed PostgreSQL | Set `CELINE_DB_NETWORK` to an existing network and `DATABASE_URL` to the reachable DSN of a dedicated database owner. If needed, create a network with `docker network create celine-net` and set `CELINE_DB_NETWORK=celine-net`. The external overlay expects the legacy login volume; if using only a DSN, `docker volume create celine_world_db_login` is sufficient. |

The legacy volume is marked external to protect it from Compose removal. Inside the gateway, `localhost` refers to the gateway itself.

### 2. Configure Discord and the model

Create an application and bot in the Discord Developer Portal and obtain its bot token. For a first installation, install the bot in a server you share with it and allow direct messages. Enable Developer Mode in your Discord client so you can copy your numeric **user ID**. This is the ID of the person allowed to talk to Celine.

Create a private file named `.env` next to `docker-compose.yml`. Replace the example values with your own. If the file already exists, edit its entries in place and retain the database mode selected in step 1. The example below is for a new bundled installation.

```dotenv
DISCORD_BOT_TOKEN=replace-with-your-bot-token
CELINE_ALLOWED_USER_ID=123456789012345678
CELINE_LLM_URL=http://model-server:8000/v1
MODEL_TIMEOUT=45
CELINE_DB_MODE=bundled
```

`model-server` is an example hostname. Supply the API base URL your container can reach. For the local OpenAI-compatible route, Celine uses `GET /models` when a model ID must be discovered and `POST /chat/completions` for text inference, relative to that base. Hosted routes use their provider-specific protocols and explicit model IDs. For structured tasks, the model must return a complete JSON object. Celine extracts it from supported thinking wrappers and Markdown fences before validating it. `MODEL_TIMEOUT` is a positive integer in seconds and applies to **each request**. One reply can involve separate requests for interpretation, composition, and validation. For hosted inference, select a provider, set its API key and model, and configure explicit daily and monthly spend limits. See the [inference setup guide](docs/inference.md).

### Local CELINE interface

For owner access, generate a separate random key with `docker run --rm python:3.12-slim python -c "import secrets; print(secrets.token_urlsafe(32))"`. Set `CELINE_OBSERVATORY_OWNER` in your private `.env` to the result. Keep the key separate from Discord, database and control credentials. Leave the observatory keys empty to disable access to observations.

After startup, open [CELINE on localhost](http://localhost:8971) and enter the key. Existing installations can use the same database and rebuild the gateway with `docker compose up -d --build celine-discord-gateway`. No host Node installation or data import is needed. See the [operator guide](docs/operator-guide.md) for less privileged keys, evidence inspection, privacy and troubleshooting, and the [verification report](docs/observatory-verification.md) for release limitations.

### 3. Start and verify

From the project directory, `docker compose up -d` automatically loads the adjacent `.env` for variable interpolation.

```sh
docker compose up -d --build --wait
docker compose exec celine-discord-gateway python -m celine.admin smoke
docker compose exec celine-discord-gateway python -m celine.admin inspect
```

A healthy container has database access, a recent scheduler heartbeat, and a connected Discord Gateway. The smoke check queries the local model list or checks the hosted route configuration without a paid call. The inspection command shows the current activity, its start and end times, its selection reason, recent events, and delivery state. To verify the complete path through inference and Discord, send Celine a DM from the authorized account. “What were you doing?” is a useful first question. During sleep or a required assessment, the message can remain queued until she becomes available.

### Optional connection settings

For drawings, set `CELINE_VISUAL_ENABLED=true` in `.env` and run `docker compose up -d --build`; the internal renderer is already part of the base deployment, and no profile flag is required. For voice, append `compose.voice.yml` to the selected Compose file list, set the voice flag and channel, and provision checkpoints as described in the [voice guide](docs/discord-voice.md). Hosted inference does not require the CUDA voice overlay.

| Variable | Default or behavior |
| --- | --- |
| `CELINE_MODEL` | Optional local discovery uses the first served ID. Hosted inference requires an explicit model ID. |
| `CELINE_TIMEZONE` | Compose supplies `Asia/Kolkata`. Set an IANA zone such as `Europe/London` to change local routine times and the interpretation of appointments. |
| `CELINE_DM_ENABLED`, `CELINE_ALLOWED_DM_CHANNEL_ID` | DMs are enabled by default. A DM channel ID restricts the destination and lets the bridge locate that channel when recovering missed messages. |
| `CELINE_ALLOWED_GUILDS`, `CELINE_ALLOWED_CHANNELS` | Set both lists to enable server conversations. Guild means Discord server. The sender must also be in `CELINE_ALLOWED_USER_ID`. The ID lists accept comma-separated values. |
| `CELINE_PROACTIVE_CHANNELS` | Further limits where Celine can initiate contact. Ordinary channel and participant authorization still applies. |
| `CELINE_FORWARD_WEBHOOK`, `CELINE_WEBHOOK_URL`, `CELINE_INGEST_SECRET` | Forwarding defaults to off. Enable it to mirror incoming messages to an external observer. The receiver authenticates the `X-Celine-Secret` header and can deduplicate on `discord_message_id`. Celine already sends her own replies. |
| `CELINE_CONTROL_SECRET` | Authenticates the optional `POST /presence` interface. This route accepts the presence corresponding to the current world state. A conflicting request receives HTTP 409. |
| `CELINE_USER_NAME` | Optional character-name substitution when set in the gateway process environment; defaults to `the assigned participant`. The standard Compose file does not forward this variable from `.env`; use a local Compose environment override if needed. This does not change Discord authorization. |

For server conversations, enable **Message Content Intent** under the application’s **Bot → Privileged Gateway Intents** settings. Grant the bot **View Channel**, **Send Messages**, and **Read Message History** in the selected channel. Multiple authorized accounts share one Celine and one calendar. Conversation and fact retrieval use both the participant ID and the channel ID.

## How a conversation works

**Time and availability.** The world checks its clock every 60 seconds by default. A heartbeat compares the current time with the next activity boundary. Reading can therefore last 45 minutes across many heartbeats without generating new dialogue. During sleep Celine appears invisible. A required assessment sets Do Not Disturb. Reading generally sets Idle, and an appointment sets Online. Status changes use public activity labels and a throttle so repeated heartbeats do not flood Discord.

**Receiving a message.** The bridge checks the sender and destination and saves the message under its Discord ID. A duplicate Gateway event refers to the same saved message. The inbox appraises the message in the context of Celine's current activity, needs, concerns and shared history. Celine can acknowledge it while continuing what she was doing, defer, stay silent, or choose to talk. Protected obligations retain priority.

**Interpreting an agreement.** The model can propose booking, rescheduling, cancellation, or a contact preference. A proposed change must include evidence from the participant’s message. The application validates the proposal, resolves local time, checks for conflicts, and commits accepted changes in a database transaction. Calendar acknowledgments are composed from the result. For ordinary dialogue, the inbox commits the intended meaning and evidence before wording starts. The default appointment lasts 30 minutes, with supported durations of 5–120 minutes and a default booking horizon of 90 days. Ambiguous or nonexistent local times around daylight-saving transitions require clarification.

**Remembering.** Celine has several kinds of evidence available when answering a question.

| Question | Evidence used |
| --- | --- |
| “What were you doing before I wrote?” | Recorded activity intervals, their timestamps, and the transition into conversation |
| “Do you remember how I take my tea?” | A relevant participant statement retained with its source message, topic, and confidence. A newer correction can supersede the earlier fact. |
| “Are we still meeting tomorrow?” | The reservation, its current status, and any cancellation or replacement |
| “What did we just discuss?” | A limited set of recent incoming messages and delivered replies in this conversation |

The model receives a selection of this material. Retrieval ranks facts by matching terms, confidence, and recency. It also supplies recent dialogue, calendar entries, and activity history reaching back into the previous local day. A character budget trims this context. Generated dialogue goes through a further model check against the supplied records. Its accuracy depends on the model’s ability to follow the character and interpret the evidence.

**Delivery and outreach.** A reply or scheduled contact becomes an *outbox intent*, a database record describing what to send, where, why, and until when. A delivery worker checks eligibility, obtains wording when needed, and records Discord’s receipt. An appointment arrival expires at the end of its window. Quiet hours or a participant’s contact preference can suppress that message while the appointment itself still takes place. A completed assessment can also prompt an occasional DM when a stored statement expresses interest in the studies. Recent contact, upcoming commitments, probability, and a cooldown all affect eligibility.

### Voluntary personal check-ins

On entering a reading or rest interval, Celine can consider a DM about an ongoing project or event the participant mentioned. A concrete subject, such as preparing for an interview, gives the contact a purpose. Silence alone earns no points.

For each recent message, a warmth cue is +1 for explicit appreciation, -1 for distancing language, or 0 for neutral wording. Its weight is `w = exp(-age_days / 7)`. Smoothed warmth is `W = (1 + sum(w * (1 + cue)/2)) / (2 + sum(w))`. Reciprocity is `R = (1 + answered) / (2 + opportunities)`, counting delivered discretionary messages in the last month that had a full day to receive a reply. These English-language signals approximate interaction patterns.

Purpose strength is `P = fact_confidence * exp(-age_days / 14)`. The score `S = 0.4P + 0.3W + 0.3R` must reach `checkin_threshold` (default 0.45). A seeded daily draw per participant must also fall below `S * checkin_chance` (default 0.85). Recent contact, pending delivery, quiet hours, opt-outs, distancing cues, and imminent appointments can suppress outreach. The default cooldown is 96 hours. A persistent ledger reserves topics before wording is generated. Normalized topic labels, substantial label overlap and identical source facts suppress repeat check-ins across restarts. Paraphrases with unrelated labels can escape matching.

Set `personal_checkins` to false to disable personal outreach independently of appointments. Edit `presence_variants` to change the public phrases associated with each activity. The seed and interval start keep a phrase stable for that interval.

Ordinary dialogue can now be drafted during interpretation and validated before delivery. For model IDs beginning with koboldcpp/, the adapter supplies a grammar for structured proposals and a two-choice grammar for the grounding verdict. Other endpoints use JSON mode for proposals when supported. A short list of exact social acknowledgments can pass local validation directly. The service logs inference time by stage. Repeated malformed model output on a participant reply can produce a brief clarification through the authorized delivery queue.

## Changing the simulation

Start with the file that owns the behavior you want to change. The character card describes **who Celine is**. The world configuration describes **what can happen in her day**. Python implements the rules for deciding and recording **what actually happened**.

### Change a routine without writing Python

Open the activity catalog and daily windows in [config/world.json](config/world.json). Each catalog entry contains a public activity label, a Discord status, and a numeric priority. Each window begins at the specified local time and lasts until the next boundary. Windows start at midnight and use ascending, unique times.

For example, the supplied evening window starts at 18:30. To give Celine time for sketching, merge the following entry into the existing `activities` object.

```json
{ "sketch": ["sketching", "idle", 15] }
```

Then replace the existing 18:30 entry in `windows` with this entry:

```json
["18:30", {"read": 4, "sketch": 2, "rest": 1}]
```

The numbers are relative weights. When all three activities are eligible, reading has twice the weight of sketching. The scheduler avoids immediately repeating an activity when alternatives exist. It divides discretionary windows into seeded 35–75 minute intervals, clipping the final interval at the next boundary. A window with one choice occupies its entire interval. The example priority of 15 lets a conversation interrupt sketching. Built-in IDs such as `sleep`, `session`, `check`, `waiting`, and `talk` also participate in application logic. Changing their meaning calls for reviewing the engine and workers.

| To change | Settings in `config/world.json` |
| --- | --- |
| What the room is called and who occupies the setting | `room`, `actors` |
| Daily variation and evaluation frequency | `seed`, `windows`, `heartbeat_seconds` |
| Conversation duration and booking policy | `conversation_minutes`, `appointment_minutes`, `horizon_days` |
| Frequency and duration of unavoidable checks | `interruption_chance`, `interruption_minutes`. The default chance of `0.002` applies after a completed assessment. A previous stochastic incident within 30 days or an explicit high-priority reservation suppresses it. |
| When Celine may initiate contact | `proactive`, `quiet_hours`, `study_outreach_chance`, `study_outreach_cooldown_hours`. The default quiet interval covers midnight through 08:00. |
| Public status update frequency and delivery retries | `presence_seconds`, `retry_limit` |
| Amount of remembered context and variation in wording | `memory_limit`, `context_characters`, `temperature`. Temperature affects dialogue generation. The scheduler uses its own seed. |

### Change the character’s voice

The [original character card](celine_original_verbatim.json) is the canonical reference for Celine’s description, setting, and example dialogue. The [versioned identity profile](config/identity.v1.json) supplies compact dispositions, setting and voice to the tasks that need them.

The `DISCORD` instructions in [celine/language.py](celine/language.py) define medium-specific rendering rules. The identity profile defines the dispositions and cadence that inform those rules. The loader records a digest of the canonical card alongside the historical world policy.

### Apply and check a change

| Edited item | How to load it |
| --- | --- |
| `config/world.json`, `config/cognition.json` | Run `docker compose up -d --force-recreate celine-discord-gateway`. Both files are mounted read-only and loaded at process startup; recreating the gateway also refreshes a bind mount after an atomic file replacement. |
| `.env` | Run `docker compose up -d` to recreate the service with changed environment values. |
| Python, character card, `config/identity.v1.json`, dependency pins, or SQL migrations | Run `docker compose up -d --build --wait` to build and start the updated image. |

Use `celine.admin inspect` to check the current interval and the reason for its selection. A weighted activity may appear later in the day. For repeatable checks of a particular boundary, use the virtual clock in the test suite.

## Operating the service

**Recovery after downtime.** PostgreSQL stores a UTC timestamp marking how far the simulation has advanced. On restart, the engine visits the intervening activity and commitment boundaries in batches of up to two days per transaction. It uses the saved policy for elapsed time before applying new rules. Expired messages stay in the delivery history. On reconnect, the bridge can also recover up to 24 hours of accessible message history from authorized, known channels.

**Health and diagnosis.** The host exposes a readiness endpoint at `http://127.0.0.1:8971/health`. Use it alongside the `smoke` and `inspect` commands from installation.

| Symptom | What to check |
| --- | --- |
| Compose fails before startup | Verify the four required environment entries and that the external Docker network exists. |
| Database or migrations fail | Check database reachability from Docker, the login volume or connection URL, and the database account’s permissions. Startup validates checksums of applied migrations. |
| The world runs but the Gateway is unavailable | Check the bot token, Discord connectivity, and privileged intent settings if guild channels are enabled. |
| The bot is healthy but silent | Inspect the current activity, authorized IDs, inbox, and outbox. For proactive contact, also check quiet hours and destination preferences. Run the smoke check to test model discovery separately. |
| Model discovery works but replies fail | Check that chat completions return valid JSON content, the selected model can fit the identity profile and context, and `MODEL_TIMEOUT` allows enough time for each request. |
| Delivery is marked `uncertain` | Discord may have accepted the message before the acknowledgment was lost. Check the destination before resending. The worker uses a stable nonce to suppress duplicates within the retry window. |

**Backup and privacy.** PostgreSQL holds conversation text, source quotes, participant identifiers, calendar entries, and delivery records. Selected context is sent to the configured model server. In bundled mode, the project-scoped `db-data` volume holds the database; `db-login` and `db-admin` hold its credentials. Normal `docker compose down` preserves all three; **never use `docker compose down -v` on a world you intend to keep**. Keep the same Compose project name across upgrades. Losing a credential volume requires recovery of the original credential, not automatic rotation. Back up secrets separately and protect them. External mode retains its existing database and legacy login volume.

For bundled mode, create a consistent logical backup:

```sh
docker compose exec -T postgres sh -ec 'PGPASSWORD="$(cat /run/celine-db/password)" pg_dump -h 127.0.0.1 -U celine_world -d celine_world -Fc -w' > celine-world.dump
```

Use a binary-safe shell for redirection (e.g. Bash or PowerShell 7.4+). Protect the dump as sensitive data. Restore only to a verified empty bundled database, before starting its gateway. Use a separate Compose project for restoration rehearsals:

```sh
docker compose up -d --wait postgres
docker compose exec -T postgres sh -ec 'PGPASSWORD="$(cat /run/celine-db/password)" pg_restore -h 127.0.0.1 -U celine_world -d celine_world -w --exit-on-error --single-transaction --no-owner' < celine-world.dump
docker compose up -d --build --wait
```

Use compatible PostgreSQL versions, verify restored migration history and world state, and retain the original installation until acceptance checks pass. Do not run two gateways on independent copies of the same live Discord world. External deployments use their database operator's backup/restore process.

If initialization fails, inspect `docker compose logs db-bootstrap postgres`. Missing credentials or incomplete initialization require explicit recovery, not deletion of production volumes. The PostgreSQL image is pinned to major version 17 on Bookworm; review patch updates and back up before pulling and deploying them.

An operator can erase a participant’s application records by replacing `USER_ID` below with the numeric Discord user ID. This command deletes the participant’s transcript, preferences, commitments, sourced memories, and linked delivery records. It advances the recovery floor so the bridge does not reimport older messages. Celine’s activity intervals, Discord’s own message history, and external backups have separate lifecycles.

```sh
docker compose exec celine-discord-gateway python -m celine.admin forget USER_ID --confirm
```

## Developer guide

A single application process hosts the Discord connection and asynchronous workers. The following map follows one message from receipt through delivery.

| Implementation | Responsibility |
| --- | --- |
| [app.py](celine/app.py) and [bridge.py](celine/bridge.py) | Start the service, authorize incoming messages, reconcile presence, reconnect to Discord, and expose health information. |
| [world.py](celine/world.py) | Generate deterministic routine intervals, resolve local times, and map activity IDs to public presence. These rules can be tested without a network. |
| [engine.py](celine/engine.py) | Advance the persisted clock, interrupt or complete activities, apply calendar proposals, and create intents when events become due. |
| [contracts.py](celine/contracts.py) and [language.py](celine/language.py) | Define the supported proposals and transport interfaces, assemble character prompts, and validate model output before a state change. |
| [memory.py](celine/memory.py) and [workers.py](celine/workers.py) | Consolidate sourced facts, select relevant context, process the inbox, and dispatch eligible outbox entries. |
| [db.py](celine/db.py) and [migrations](migrations/) | Manage pooled connections and versioned schema changes. The schema separates world intervals and events, reservations and incidents, participant data, and delivery state. |
| [admin.py](celine/admin.py) | Implement operator inspection, smoke checks, and participant erasure. |

When extending behavior, put schedule decisions in the world or engine layer and leave language generation outside database transactions. For example, adding a new kind of promise requires a validated proposal, durable state, a rule for when it comes due, and a delivery or completion condition. Add schema changes as new numbered SQL migration files. The world-row lock serializes calendar changes, the reservation constraint prevents overlaps, and advisory locks coordinate the Gateway and workers.

Run the automated suite from the repository root:

```sh
python tools/test.py
python tools/test_deployment.py
```

The [test runner](tools/test.py) builds a test image, creates an isolated PostgreSQL 17 container, runs the real migrations, and cleans up the disposable database. The [deployment smoke test](tools/test_deployment.py) checks the base, voice and external Compose configurations, starts the actual bundled database, verifies authentication and role restrictions, applies all migrations, and checks persistence across container teardown and recreation in a disposable project. Virtual time makes tomorrow’s appointment testable in seconds. Discord delivery and the model protocol use test doubles. Start with [world tests](tests/test_world.py) for routine rules, [pipeline tests](tests/test_pipeline.py) for persistence and appointment behavior, and [protocol tests](tests/test_protocol.py) for model responses and Discord authorization.

## Discord voice calls

Ask Celine in your authorized DM to join voice, then enter the configured private
Discord voice channel. You can ask her to leave from voice or DM. Celine can also
invite you when an existing intention gives her a reason to talk and she judges
a synchronous conversation worthwhile. The call picks up the DM topic or the
purpose of her invitation. Text and voice use the same participant memories,
world state, and commitments.

Voice uses Faster Whisper and OmniVoice inside the gateway container on an
NVIDIA GPU. The operator selects one voice channel and provisions the licensed
checkpoints once. Subsequent starts use the normal `docker compose up -d` command.
Speech audio stays in transient application buffers. If you use a remote
dialogue or embedding provider, recognized text can be sent to that provider as
part of the normal cognitive pipeline.

See the [voice operator guide](docs/discord-voice.md) for permissions, GPU
setup, checkpoint licensing, configuration, and live Discord validation.
