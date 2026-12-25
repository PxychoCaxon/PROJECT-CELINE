# Operating Celine’s cognitive runtime

**Scope:** current cognitive behavior, research, retention, drawings and developer diagnostics. Use [installation](../OPERATIONS.md#first-time-installation), [inference configuration](inference.md) and the [configuration reference](../config/README.md) for setup and exact defaults. Dated test results and change inventories below describe their original revisions; they are not claims of a new end-to-end verification.

The [local operator guide](operator-guide.md) explains how to follow retained events, cognition transitions, memory evidence and worker stages. See [Cognition Observatory architecture](observatory.md) for read boundaries, the data and process matrices and the differences between a stored decision, a scheduled job and a running worker.


An authorized participant can send a drawing, discuss it, leave for a few hours and return to the same conversation. An independent reading session can find a related idea in a feed. The application can retain the idea privately, investigate it later, or ask the dispatcher to share it. A participant message can bring a pending discovery into the conversation. Its intention remains available when another topic takes precedence.

## Upgrade and verify

The gateway uses bundled PostgreSQL 17 by default or an explicitly selected external PostgreSQL deployment. Preserve the selected database mode and existing world. The image uses Pillow for image decoding and defusedxml for RSS/Atom. Startup verifies and applies numbered migrations through `016_epistemic_state.sql` under the existing migration lock; migration 008 introduced visual artifacts, 009–013 assessments and actor learning, 014 voice, 015 inference accounting, and 016 scoped propositions, evidence, research attempts and correction history. See the [subjective state lifecycle](subjective-state.md) for the decision flow.

Use the normal image build and startup procedure in [installation and operations](../OPERATIONS.md#first-time-installation). Preserve the database mode, Compose project name, existing volume names and any selected override files when following commands in this guide. A bare `docker compose` command assumes the correct `COMPOSE_FILE` list is already configured in `.env`. Run these checks inside the upgraded application container.

```sh
python -m celine.admin smoke
python -m celine.admin capabilities
python -m celine.admin inspect
```

The first command checks readiness and local model discovery or hosted route configuration. The second reports configuration and renderer health without running paid vision or embedding probes by default. Add `--live` to `capabilities` only to intentionally run those optional probes (which may consume hosted budget). The third shows activity, appointments, queue states, provider health, model usage and decisions. The HTTP readiness endpoint measures Discord, database and heartbeat health. A healthy response can coexist with an unavailable optional model or feed.

## Model and provider configuration

For local inference, `CELINE_LLM_URL` specifies a reachable OpenAI-compatible base (for example `http://model-server:8000/v1`); hosted inference instead uses an explicit provider, model, credentials and both USD limits. `MODEL_TIMEOUT` is the per-request timeout in seconds. [Inference configuration](inference.md) is authoritative for provider protocols, named routes, capability flags and budgets. The table below lists legacy local model settings and media integrations; named hosted routes may override these model selections.

| Variable | Purpose |
| --- | --- |
| `CELINE_VISION_URL` | Alternate trusted OpenAI-style API base for vision. Defaults to the primary API base. |
| `CELINE_VISION_MODEL` | Exact vision model ID. Without one the gateway uses the primary model or discovers a model on the alternate endpoint. Real attachment pixels are submitted only after the route passes a visual probe. |
| `CELINE_READING_MODEL` | Model on the primary endpoint for structured content comprehension and discovery decisions. |
| `CELINE_REFLECTION_MODEL` | Model on the primary endpoint for reflection and conversation summaries. |
| `CELINE_EMBEDDING_MODEL` | Model on the primary endpoint serving `/embeddings`. Leave unset to use lexical and concept retrieval. |
| `CELINE_AUDIO_MODEL` | Enables `/audio/transcriptions` for an operator-supplied, authorized WAV file. |
| `CELINE_YOUTUBE_KEY` | YouTube Data API v3 key for autonomous search and detailed metadata. Public oEmbed metadata is a fallback for a participant-supplied link. |
| `CELINE_YOUTUBE_CAPTIONS_TOKEN` | Optional OAuth access token with caption-download privileges for the videos it covers. The operator manages token refresh. Listing a track and downloading it require separate requests. |

Independent material is selected from configured feeds and YouTube searches. The default feeds cover evolution, game theory and planetary science. The arXiv feed supplies preprint abstracts. Set each feed’s `id`, HTTPS `url`, `topic` and `reliability` in `config/cognition.json`. Optional `hours` overrides polling frequency and `article_hosts` allows exact publisher hostnames for item links. Feed content, feed excerpts, accessible article text, transcripts and title-only metadata carry different coverage labels. Prefer the publisher’s final URL. Public unauthenticated requests can follow at most two redirects subject to the same destination checks; authenticated or parameterized requests reject redirects.

For authorized local captions, mount a directory read-only at `/run/celine-media`. Name each file after the 11-character YouTube video ID with a `.json` extension. The format is an array of timestamped segments, for example `[{"start":0.0,"text":"First statement"}]`. An authorized `.wav` file for the same ID can be transcribed when an audio model is configured. The service does not download a video’s audio. If the available providers cannot supply captions, conversation uses the available metadata. YouTube’s caption download API requires permission to edit the video. [YouTube caption download documentation](https://developers.google.com/youtube/data/reference/rest/v3/captions/download)

## Runtime policy

Edit [config/cognition.json](../config/cognition.json) for cognition and provider settings and [config/world.json](../config/world.json) for the routine and calendar. Restart the service to load changes. An existing world configuration can override individual cognitive defaults. The world replays elapsed intervals using the policy in effect during downtime.

| Settings | Defaults and effects |
| --- | --- |
| `heartbeat_seconds`, `zone`, `windows` | 60 seconds, Asia/Kolkata, sleep 00:30–08:00. A heartbeat advances the simulation without invoking a model. |
| `debounce_seconds`, `max_latency_hours` | Aggregate a bounded burst within 1.2 seconds. A pending turn reaching 24 hours expires with a journal event. |
| `idle_minutes`, `away_minutes`, `thread_days`, `summary_turns` | 15 minutes to idle, 90 minutes to infer absence, seven days for an unresolved thread, and 12 incoming turns between summary opportunities. An explicit timed wait can resolve earlier. |
| `proactive`, `quiet_hours`, `proactive_daily`, `proactive_cooldown_hours` | Enable ordinary outreach, with quiet hours 00:00–08:00, a two-message daily maximum per participant and a four-hour interval. Participant settings and authorized destinations still apply. |
| `proactive_threshold`, `topic_cooldown_hours` | Legacy discovery utility threshold retained for configuration compatibility, and a 48-hour repeated-topic interval. Explicit appointments use the calendar. |
| `youtube_browsing`, `rss_reading` | Independent switches for autonomous YouTube discovery and RSS polling/reading. Directly supplied links enter through the authorized conversation. |
| `youtube_sessions`, `youtube_candidates`, `rss_sessions`, `rss_candidates` | At most two sessions per provider per local day. Examine at most three YouTube or two RSS candidates and select at most one item per session. |
| `rss_poll_hours`, `video_min_seconds`, `video_max_seconds`, `youtube_daily_requests` | Poll every four hours, consider autonomous videos of 15–900 seconds and allow up to 60 official API requests per UTC day. Google enforces its own project quotas. |
| `interest_alpha`, `research_depth` | Engagement updates personal interests with EMA alpha 0.08. By default, defer a question after three consecutive attempts without a new grounded passage. |
| `retention`, `reflection`, `dream_associations` | Control persistent memory encoding/retrieval, nightly consolidation, and generated associations. The existing operational transcript, agreement and delivery ledgers support recovery and participant erasure. |
| `optional_models` | Disables vision, embeddings, optional audio, autonomous model processing and alternate model selection when false. The primary text model serves the existing chat path. |
| `working_days`, `memory_limit`, `context_characters` | Temporary visual interpretations expire after seven days. Semantic recall is capped at eight ranked memories by default. Beliefs, episodes, impressions and active recall have reserved space. Serialized data has a 30,000-character shipped budget (`context_characters` in `config/world.json`). Task-specific identity and instructions are added separately. |
| `retention_threshold`, `importance_weights` | New nightly runs select up to three candidates per batch of original records and apply the configured importance threshold. The six heuristic weights still apply when resuming legacy consolidation checkpoints. Calendar reservations and directly recorded corrections have their own persistence rules. |
| `images_per_message`, `image_bytes`, `image_pixels`, `urls_per_message` | Defaults of three supported images, 8 MiB per image, 16 million decoded pixels, and three recognized media URLs per message. Image pixels are decoded in memory. Attachment references are cleared after successful processing. |
| `media_characters`, `chunk_characters` | Retain up to 48,000 characters of accessible material for comprehension. Summarize chunks of 3,500 characters, preserving coverage when only an excerpt fits. |
| `daily_interaction_calls`, `daily_optional_calls`, `daily_background_calls`, `daily_reflection_calls` | Separate local-day budgets of 1,200 interaction, 160 optional perception/embedding, 80 discovery/reading and 60 reflection/summary calls. Usage includes failed requests and provider-reported token counts. |

## Reading, learning and dreams

RSS polling is acquisition, not learning: configured feed records are discovered and cached without a model call. During eligible reading opportunities the worker selects material, examines available content (including excerpts or abstracts), and interprets it with the configured reading route. With retention enabled, notes can become private memories carrying source identity and available evidence. Long sources use structured extraction. Active investigations and conflicts can use critical examination within the existing per-chunk call count. Deeper reading can retain up to six checked excerpts from across the source. Questions accumulate candidate answers, conflicts and unproductive attempts. A single passage can advance a question while leaving its resolution open. Neither a discovered item nor a reading interval alone proves that a source was examined or retained. The system changes persistent records and policies, not model weights.

When reflection is enabled, sleep creates opportunities to consolidate the previous day's experiences and scoped conversations. New runs select candidates directly from original records and retain their source excerpts in the same transaction as the checkpoint. With `dream_associations=true`, private consolidation can also consider up to eight unsuperseded RSS, web or YouTube source memories from that period. A model may abstain or propose a tentative association referencing two or three supplied IDs. A retained hypothesis starts at confidence 0.35 and importance 0.4 and links to its sources. A test and a failure boundary are required to open a research question and an EXPLORE goal. It is not a verified finding or an invented sensory experience. Checkpoints preserve partial work; eligibility, available evidence, retention and model budgets determine whether a dream occurs. See [reflection](../celine/reflection.py), [experience](../celine/experience.py), and the [subjective state guide](subjective-state.md).

## Persistence and privacy

A Discord ID deduplicates an incoming message. The journal records the authorized source, time, correlation and causal parent where available, schema version and world version. Runnable events have a unique key, deadline, processing status, retry count and checkpoint. A worker claims one event with a PostgreSQL lease. Reading and reflection checkpoint progress between bounded pieces of work. Model and provider calls take place outside world transactions. A restart can repeat an unfinished inference request.

Celine’s interests belong to the character. Explicit participant statements retain a participant and channel scope. The shared retrieval function combines lexical ranking, topic aliases, confidence, time, importance, participant relevance and optional embeddings. If the DBA has installed a visible pgvector extension, retrieval can use its cosine operator. Otherwise it ranks a bounded shortlist in Python. Calendar reservations use direct queries. Conflicting claims keep evidence links. Reflection processes public experiences and each participant/channel separately. A bounded review route searches dormant and superseded memories during reading. Supported mechanism cues can also retrieve a sourced analogy with its applicability conditions and failure boundary.

The dispatcher checks recipient authorization, opt-outs, quiet time, current activity, recent contact, pending direct messages and shared outreach budgets. Corrections for delivered practical discoveries use these same checks and revalidate the underlying revision before dispatch. Discovery intentions retain the public source observation and participant/channel scope. Quiet hours, active conversations and cooldowns defer execution. The final dispatch claim is serialized with inbound world updates. Once an HTTP send has started, a newly arriving message cannot recall it. Discord receipts and the existing nonce recovery policy govern delivery after acknowledgment loss.

Only selected context is sent to the configured model endpoint. The application stores no original image files. A completed media job can keep a private cognitive summary of public material. An operator can use the existing `python -m celine.admin forget USER_ID --confirm` command to erase a participant’s records, including derived memories, media observations, conversation summaries and partial private reflection. Discord, model-server logs, external webhook receivers and backups have their own retention policies.

## Diagnosis

| Observation | Interpretation and next check |
| --- | --- |
| Model discovery succeeds but the vision probe fails | Confirm the selected route accepts OpenAI-style image input and correctly identifies the two colors. Failed probes are cached for five minutes. |
| A shared video has only a title | Inspect its coverage, caption authorization, supplied transcript filename and API limits. A short duration alone does not identify a Short. |
| A feed shows errors or returns no items | Check the final URL, XML content type and exact article hostnames. HTML challenge pages and unsafe addresses are rejected. |
| A reading job is pending during a conversation | The worker yields to direct messages and the current activity. Look at the job checkpoint and next due time. |
| A job has failed | Inspect its event ID, attempts and logged exception class. Repair the dependency first. A reviewed recoverable job can be requeued by setting its status to pending and due to the current time while preserving its checkpoint and deduplication key. |
| Reflection spans more than one sleep interval | Inspect the day’s usage budget, session length and checkpoint. Extraction pages original records in source order and commits candidate selection per batch. Earlier checkpoints can finish with the legacy summary sequence. |
| No discovery was sent | Check the decision trace, participant state, quiet hours, motivation and outbox. Discarding an item, retaining it privately and declining contact are valid outcomes. |

## Developer verification

Run `python tools/test.py` from the project root. The runner builds the image and starts a disposable PostgreSQL 17 database. Tests cover pre-upgrade data, image-only messages and continuity, untrusted content, scoped retrieval, partial reading recovery, belief revision, commitments, competing actions, explicit waits, a mixed reflection day and 30 days of compressed world time. Fixtures replace Discord and model responses. The model’s ability to describe a real image or sustain Celine’s voice requires separate live evaluation.

After the unit and integration suite, the runner starts a container that exits abruptly with an active conversation, a reading checkpoint, a future appointment and an incomplete reflection. A replacement container verifies all four from the same disposable database. An unstarted discovery from an earlier local day expires without making a model call.

## Intentions, experiences and goals

Inspect an intention by following its origin to the journal, its status changes in
`intention_transition`, and its delivery in `outbox`. A sent receipt fulfills a
communicative intention. An uncertain delivery requires operator reconciliation.
Discovery intentions last 72 hours by default. Ordinary social intentions last
24 hours. The participant can close a conversation and still permit later contact.

The exercise and assessment producers record measurements on activity completion.
Recent experiences, active objectives and pending intentions enter conversation
context independently of topic retrieval. Public reading records retain source
coverage. Research objectives can advance from grounded passages. Repeated passages
do not increment progress, and stalled objectives are deferred. Assessment interpretation
and behavioral selection share a default budget of 32 calls per local day.

Rebuild and restart the gateway with `docker compose up -d --build celine-discord-gateway`
using the existing deployment environment. Startup applies outstanding migrations.
Run `python tools/test.py` to exercise migration, dispatch, restart and two
30-day simulations using a disposable database. For live evaluation, run the
following inside an application environment with access to a disposable database
named `celine_test`, the configured model endpoint and a writable output directory.

```sh
python -m tests.behavioral_evaluation --live --seed 17 --output evaluation
```

Set `CELINE_TEST_URL` to the test database DSN. The harness uses simulated
participant inputs and a capturing transport. Each run writes separate chronological
dialogue, decision and intention files. Fixture wording only tests the mechanism.

## Historical baseline: intentions and goals

The following implementation inventory and executed checks belong to the earlier intentions/goal revision. Later sections and the [inference release report](release-verification.md) record additional work; do not use these counts as current acceptance results.

| Runtime change | Implementation entry points | Evidence |
| --- | --- | --- |
| Route model requests and separate dialogue wording | `Language.ask`, `Language.interpret`, `Language.render` in `celine/language.py`, the turn grammar in `celine/grammar.py`, and the proposal definition in `celine/contracts.py` | The HTTP protocol tests capture model identifiers and temperatures and reject structured interpretation output containing final dialogue. |
| Form and dispatch a discovery intention | `Experience.read`, `cognition.subjective`, `cognition.utility`, `intentions.form_social`, and `Workers.dispatch` | The RSS and YouTube tests use the default threshold. The example with zero participant relevance scores 0.815. Delivery and incorporation tests inspect the receipt and stored lifecycle state. |
| Defer contact and recover | `Workers.eligible`, `Workers.defer`, `temporal.expectation`, the outbox foreign key, and the database transition triggers | Tests exercise conversation closure, quiet hours, newer turns, opt-out, multiple dispatch connections, uncertain acknowledgment, inference failure, sleep and restart. |
| Record experiences and interpretations | `Engine.advance`, `world_experience.completed`, `Experience.interpret_experience`, and the reflection worker | State perturbations change measured performance. A completed experience supplies the recorded outcome used by the social delivery tests. |
| Pursue objectives independently | `goals.create`, `goals.progress`, `autonomy.discretionary`, `Experience.review`, and `decision.select` | Separate tests measure private exercise progress and complete research from a passage in examined material. The research test produces zero outbox rows. |
| Recall scoped state | `memory.context`, `knowledge.retrieve`, `self_state.context`, and `celine.admin forget` | Tests cover participant isolation, scoped conversation experiences and deletion while a reflection checkpoint exists. |
| Upgrade and inspect | `db.migrate`, `migrations/005_intentions.sql`, and `celine.admin inspect` | The upgrade test runs earlier migrations, inserts legacy data, upgrades twice and checks both a pending delivery and an in-flight delivery with uncertain acknowledgment. |

### Files

Added `celine/intentions.py`, `celine/world_experience.py`, `celine/goals.py`,
`celine/self_state.py`, `celine/decision.py`, `migrations/005_intentions.sql`, and
`tests/behavioral_evaluation.py`.

Modified the runtime modules `admin.py`, `autonomy.py`, `checkins.py`,
`cognition.py`, `contracts.py`, `db.py`, `engine.py`, `experience.py`,
`grammar.py`, `knowledge.py`, `language.py`, `memory.py`, `reflection.py`,
`temporal.py`, `workers.py`, and `world.py` under `celine/`. Configuration,
test-runner, regression-test and operational changes are in
`config/cognition.json`, `tools/test.py`, `tests/test_cognition.py`,
`tests/test_protocol.py`, and this document.

### Evaluation scope

The revision uses the existing outbox as the persistent dispatch queue for
communicative intentions. Its transaction triggers update intention status and
append lifecycle history. Private actions use the journal worker or the activity
scheduler. A pending discovery from an older installation can be imported when
the original examined event and comprehension checkpoint provide evidence.
Downtime with an older policy can lack the inputs for reconstructing physical
measurements.

The model-list request to the configured endpoint timed out, including a second
probe after work resumed. Live dialogue quality is unevaluated. The simulated
transport measures application delivery behavior. Source-link checks detect
missing canonical links on delivered discoveries. Natural-language factual
accuracy and characterization still require transcript review. Production
deployment and production database migration were outside the verification run.

### Executed checks

The pre-change Docker test runner completed successfully. The final command
`C:/Users/admin/miniconda3/python.exe tools/test.py` exited with status 0.
It ran 57 unittest cases in 37.805 seconds against disposable PostgreSQL 17.
The prepare/recover fixture then passed across replacement application containers.
The two simulations below ran afterward. `ruff check celine tests tools` also passed.

| Thirty simulated days | Seed 17 | Seed 83 |
| --- | ---: | ---: |
| Exercise / assessment / media experiences | 37 / 30 / 9 | 39 / 30 / 9 |
| Significant experiences interpreted | 9 | 8 |
| Goals created / progress updates / completed / abandoned | 1 / 3 / 0 / 1 | 0 / 0 / 0 / 0 |
| Private media examinations | 9 | 9 |
| Discovery / personal experience intentions formed | 1 / 3 | 2 / 2 |
| Deferral transitions / fulfilled / expired | 13 / 4 / 0 | 15 / 2 / 2 |
| Discovery deliveries / private discovery decisions | 1 / 8 | 0 / 7 |
| Non-media autonomous deliveries / ordinary replies | 3 / 13 | 2 / 10 |
| Duplicate receipts / missing source links / daily budget violations | 0 / 0 / 0 | 0 / 0 / 0 |

Seed 17 deferred execution five times for activity restrictions, four for a
busy thread, three for quiet hours and once for cooldown. Seed 83 recorded one
activity deferral, eight thread deferrals and six quiet-hour deferrals. Both
runs included private preferences, below-threshold discoveries and empty
candidate sets. The goal in seed 17 exhausted its investigation budget.
A separate regression test demonstrated goal completion from source evidence.

| Metered model task | Seed 17 | Seed 83 |
| --- | ---: | ---: |
| Decision | 6 | 3 |
| Discovery | 19 | 19 |
| Experience interpretation | 4 | 3 |
| Participant interpretation | 11 | 12 |
| Reading | 23 | 20 |
| Validation | 17 | 12 |
| Wording | 17 | 12 |

The evaluation measured five model-budget groups. Reflection processing was
exercised separately by the month-long consolidation and replacement-container
tests. The two behavioral runs used controlled inference, provider and transport
fixtures. The numbers describe these particular inputs and seeds.

## Causal continuity and media diagnostics

Migration `007_causal_continuity.sql` extends the same world, cognition and delivery
runtime. The earlier results above are the baseline. Three gaps drove the changes.
Media appraisal required both a SHARE decision and a utility cutoff. A busy thread
could outlast the resulting intention. The newer structured turn path also skipped
the older integration step that could fold a discovery into a reply.

- **Assessment and thought.** The scheduler stores the stimulus and condition when
  a session begins. Completion records an attributable response and outcome.
  Tone transitions and held-out examples have reproducible checks. Ambiguous
  measurements retain an explicit unknown result. An appraisal can open a public
  research question or ask for a matched assessment. Reading records the new
  source and any verified quotation as research evidence. Existing belief links
  continue to carry supporting and contradictory evidence and adjust confidence.
- **Discovery and motive.** The journal job ID correlates acquisition, selection,
  comprehension and appraisal. The experience stores source coverage and the
  observation. A separate discovery motivation stores purpose, personal reason,
  strength, salience and public evidence. The old threshold no longer vetoes a
  motivated discovery. Utility still ranks competing actions. Same-subject research
  can reinforce recent motives, and a relevant incoming turn can make a recent
  private, expired or unused motive available for selection. A recalled candidate
  can enter that reply only if the turn actually selects it.
- **Eligibility and consequence.** Quiet hours, contact preferences, activity,
  current conversation and transport eligibility remain enforced by the outbox.
  Ordinary waits age into inferred absence. A participant's explicit request for
  space retains its own state. An intentional response deferral records its
  original message, rationale, review time and deadline. A later reply can express
  a pending discovery and can send the canonical source as a second message.
  A newer turn can supersede the unsent continuation. The final receipt fulfills
  the intention, and an uncertain acknowledgment keeps the existing reconciliation
  path.

### Upgrade and operate

Build and restart with the existing Compose deployment. Startup takes the migration
lock and applies the additive schema changes. The new tables are
`media_stage`, `media_provider_health`, `discovery_motivation` and
`research_evidence`. The migration adds assessment stimulus, interest provenance,
thought interpretation and salience, a motive reference on intentions, and a
continuation record on the outbox. Earlier rows remain readable. An assessment
already in progress at upgrade derives its stimulus from its recorded start.
Earlier discovery intentions do not require a new motive record to dispatch.

```sh
docker compose up -d --build celine-discord-gateway
docker compose exec celine-discord-gateway python -m celine.admin media --days 7
docker compose exec celine-discord-gateway python -m celine.admin media --opportunity 123
```

The funnel reports a time cohort based on opportunity creation. The per-opportunity
view shows candidate and coverage data, appraisal, and dispatch history. Use it
alongside `celine.admin inspect` for pending jobs and daily inference usage.

| Setting | Purpose |
| --- | --- |
| `CELINE_YOUTUBE_KEY` | Enables autonomous YouTube search and metadata requests. Transcript and authorized captions or local audio remain distinct capabilities. |
| `CELINE_BRAVE_KEY` | Enables the optional Brave Web Search adapter. Configure the key in Compose and set exact permitted article hosts in `web_article_hosts`. An accessible article or an indexed excerpt can be examined. [Brave Search API reference](https://api-dashboard.search.brave.com/documentation/services/web-search) |
| `web_search`, `web_sessions`, `web_candidates`, `web_daily_requests` | Enable web search with defaults of one session, four results per session and a twelve-request daily ceiling. |
| `feeds` | Configured RSS and Atom sources. JPL research news adds planetary science and instrumentation to the original feeds. [JPL feed listing](https://www.jpl.nasa.gov/rss/) |
| `proactive_threshold` | Accepted for existing configurations. Discovery appraisal uses a durable purpose and ranks allowed delivery candidates instead of applying this cutoff. |

Provider checks run asynchronously at startup and back off on failure. A feed
poll supplies its readiness evidence. Public unauthenticated requests can follow
at most two redirects. Each hop must pass the same hostname, HTTPS and public
address checks. Authenticated requests reject redirects. An endpoint can supply
metadata while transcript access remains unavailable for a particular video.

### Implementation map

| Files | Change |
| --- | --- |
| `media.py`, `experience.py`, `autonomy.py`, `app.py`, `db.py` | Provider acquisition, startup capability checks, opportunity scheduling, checkpoints and acquisition diagnostics. |
| `world_experience.py`, `engine.py`, `goals.py`, `mental_state.py`, `reflection.py`, `self_state.py` | Assessment stimuli and consequences, evidence-linked questions, and cognitive context. |
| `cognition.py`, `intentions.py`, `workers.py`, `temporal.py` | Appraisal-derived motives, reintegration into replies, durable deferral and receipt-based completion. |
| `contracts.py`, `grammar.py`, `language.py` | Selection fields for a relevant intention and source continuation, and context trimming that preserves selected evidence. |
| `admin.py`, `world.py`, `config/cognition.json`, `docker-compose.yml`, `migrations/007_causal_continuity.sql` | Operator controls, diagnostics and migration. |
| `tests/test_cognition.py`, `tests/test_protocol.py`, `tests/behavioral_evaluation.py`, `tools/test.py` | Runtime and context regression tests and matched fixture simulations with and without a participant. |

### Historical verification scope

These measurements were recorded for the causal-continuity revision, before later migrations and provider changes.


`python tools/test.py` exercises migrations, PostgreSQL integration, restart
recovery, and matched 30-day fixture worlds. Within each seed the participant-free
run receives the same timed provider fixtures. For a chronological transcript,
the evaluation module accepts `--output` and saves the transcript, decisions and
intention history to separate JSON files. Optional `--live` uses the configured
language model with the disposable database and capturing transport.

Model discovery timed out in this workspace. The fixture transcripts establish
which action and evidence reached delivery, while live voice, blinded comparison,
and actual Discord delivery still need verification. A direct probe of the
configured YouTube key returned HTTP 200 for both search and metadata. The
configured environment had no Brave key or authorized caption token. The current
thought projection tracks public research and assessment work. General
participant-specific concerns remain in the scoped subjective state. The
implemented conversation continuation is a canonical source link. Broader
multi-message plans and long-term characterization need separate evaluation.

The final Docker run passed 69 tests and the replacement-container fixture.
The four simulations passed the link, duplicate receipt and model-budget checks.
The existing restart fixture exercises persisted reading, calendar, reflection
and a sealed conversational decision. Deferred replies additionally passed
replacement-worker verification in the integration suite.

| Thirty simulated days | Baseline 17 | Revised 17 | No participant 17 | Baseline 83 | Revised 83 | No participant 83 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Substantive assessments with stored stimuli | — | 30 | 30 | — | 30 | 30 |
| Independent media examinations | 9 | 9 | 9 | 9 | 9 | 9 |
| Persistent research threads | — | 2 | 2 | — | 3 | 2 |
| Research evidence records | — | 5 | 5 | — | 7 | 7 |
| Interest changes | — | 3 | 3 | — | 3 | 3 |
| Goal progress updates | 3 | 3 | 3 | 0 | 4 | 5 |
| Discovery motives | — | 3 | 3 | — | 4 | 4 |
| Discovery deliveries | 1 | 2 | 0 | 0 | 0 | 0 |
| Other autonomous deliveries | 3 | 3 | 0 | 2 | 2 | 0 |

Seed 83 formed discovery intentions, then recorded three expirations. Busy
threads and quiet hours accounted for most deferrals. Neither revised
30-day participant-present run completed a research goal. A controlled
assessment-to-reading integration test completed a goal with a quoted passage
and preserved the assessment and reading as separate evidence records.

## Visual cognition

After an independent reading or assessment has been appraised, the cognitive worker can consider drawing. Its proposal identifies the evidence, purpose, visual advantage, and expected effort. The scheduler chooses discretionary time and preserves remaining work if a protected activity or appointment intervenes. A late arrival, closed conversation, or unavailable renderer can leave the drawing in PostgreSQL with no message sent.

The composition worker supplies semantic nodes and relationships, or bounded primitives for a sketch. The renderer assigns geometry and exports an editable Excalidraw scene and PNG. A recorded assessment chart reads exact values from assessment outcomes. It groups observations by protocol, condition, and a bounded difficulty range, and retains the contributing observations. Tentative, contradictory, and hypothetical relationships carry labels and dashed edges. Research drawings retain source references and coverage such as excerpts or abstracts.

An explicit request can create a drawing, retrieve a visible historical version, or revise a participant-scoped drawing. Celine can reconstruct an uploaded raster diagram when vision has enough visible evidence. With editable ingestion enabled she can change text, color, or the position of supported unbound elements from a supplied `.excalidraw` file. A requested edit to a previously shared independent drawing creates a participant-scoped copy. Reflection sees compact drawing records in their original scope.

In Discord, try “draw me a cat using Excalidraw,” then “give the cat a little hat and make its eyes green.” To get the PNG and source file together, ask “send me the editable Excalidraw version too.” Sketches support arbitrary subjects composed from layered shapes, text, freehand strokes, and open or closed paths. They can use custom colors, canvas backgrounds, and stroke and fill styles. Titles serve as artifact metadata for sketches. Flowcharts, concept maps, and recorded-value charts keep their analytical layout and evidence rules.

Rendering completion and outreach are separate decisions. A sharing evaluation can form a `SHARE_ARTIFACT` intention if recent participant evidence supports the topic. The outbox still enforces allowlists, quiet hours, opt-outs, active conversations, cooldowns, and protected activities. It pins the chosen revision, sends its PNG and optional editable file through Discord's multipart endpoint, and records message and attachment IDs. History for independently created drawings exposes only versions confirmed sent to that participant and channel.

### Enable and operate

Set `CELINE_VISUAL_ENABLED=true` in `.env` and start the standard Compose deployment. The voice overlay uses the same setting.

```sh
docker compose up -d --build
docker compose exec celine-discord-gateway python -m celine.admin capabilities
docker compose exec celine-discord-gateway python -m celine.admin inspect
```

The renderer address defaults to `http://celine-renderer:8080`. The renderer joins an internal Docker network with the gateway. It has no published ports, database login, or Discord credentials. The image installs Chromium and bundles the pinned Excalidraw JavaScript package and fonts. It uses a 1 GiB memory limit and 256 MiB of shared memory, with one active rendering job by default. Image builds fetch dependencies. Rendering runs locally with browser requests limited to bundled assets. The optional capability probe reports HTTP availability independently of gateway readiness.

The private `GET /health` endpoint reports the enablement state, supported schema version, and active render count when enabled. `POST /render` takes a JSON specification with `schema_version: 1`, a stable `request_id`, `type`, `title`, `formats`, and the type-specific content. Diagram content uses `nodes` and `edges`, charts use `values`, sketches use `primitives`, and editable revisions use `scene` and `operations`. Output entries include byte length, SHA-256, and base64 PNG or UTF-8 scene and SVG data. Errors distinguish invalid specifications, unsupported drawing types, resource bounds, timeouts, and internal failures.

To disable drawing, set `CELINE_VISUAL_ENABLED=false` and run `docker compose up -d` again. The renderer process serves a disabled health status and rejects render requests before loading Playwright or launching Chromium. Existing drawings remain subject to the retention policy. If rendering stalls after enabling it, check `docker compose ps celine-renderer` and `docker compose logs celine-renderer`. The gateway's capabilities command distinguishes disabled from an endpoint that is unreachable or still starting. Pending jobs can retry during temporary outages.

| Setting | Default and effect |
| --- | --- |
| `visual_enabled` | Off. The environment setting overrides the file. |
| `visual_requested`, `visual_autonomous`, `visual_creative`, `visual_sharing` | On when visual cognition is enabled. Each switch gates the corresponding activity. Autonomous drawing also requires retention and optional models. |
| `visual_ingest` | Off. Enable to accept bounded editable uploads from authorized Discord participants. |
| `visual_daily_model_calls`, `visual_daily_renders` | 12 drawing-related calls and 16 render attempts per local day. Model calls also count against their existing interaction or autonomy budget. |
| `visual_concurrency`, `visual_timeout`, `visual_retry_limit` | One render worker, 24 seconds per request, up to four attempts. Up to two workers are supported. |
| `visual_scene_elements` | 64 semantic scene entries by default and configurable up to 128. Sketches allow up to 96 points per path and 1,536 points including contour closures. Diagram, export, and storage bounds also apply. |
| `visual_brief_model_tokens`, `visual_model_tokens` | 4,096 completion tokens for ordinary sketches and 8,192 for detailed compositions and revisions. Provider reasoning can count toward these ceilings. |
| `model_completion_tokens` | 4,096 completion tokens for ordinary model calls. Text and vision remove supported reasoning wrappers before checking the actual answer against the task schema. |
| `visual_preview_bytes`, `visual_attachment_bytes` | 2 MiB saved PNG and 4 MiB per Discord file. Bounded compression or downscaling is attempted when necessary. |
| `visual_artifact_bytes`, `visual_storage_bytes` | 8 MiB per artifact across revisions and 256 MiB in aggregate for specifications, editable scenes, and previews. |
| `visual_retention_days`, `visual_revision_days` | 90 days from the most recent artifact update and 45 days for previous revisions. Pending, sending, or uncertain deliveries pin their referenced revisions. |

### Persistence and recovery

Migration `008_visual_artifacts.sql` adds artifact, revision, evidence, and rendering job tables. It adds an attachment reference and receipt IDs to the existing outbox. Every job has a stable identity, an expiring claim, and bounded retries. Rendering happens outside world transactions. A successful result commits the preview, scene, and current revision pointer together. A failed revision leaves the prior scene available. The editable scene and PNG are covered by normal PostgreSQL backups. The service API can export SVG on request.

Participant-level `forget` removes scoped drawings, their revisions and jobs, related intentions, and outbox records. Live Discord history and previously generated database backups have their own retention boundaries. Restrict access to backups and expire them under the deployment's policy.

### Verification and limits

The following evidence describes the visual-cognition implementation and its fixture coverage; it does not establish present live Discord or model quality.


The renderer tests exercise graph layouts, line and bar charts, sketches, editable revisions, invalid inputs and output signatures. Run the same tests without network access using the built image.

```sh
docker build -t celine-renderer:test renderer
docker run --rm --network none --read-only --tmpfs /tmp --shm-size 256m celine-renderer:test npm test
```

The PostgreSQL suite exercises scoped recall, job claims and recovery, checkpoints across assessments, historical revisions, and pinned delivery. It can exercise the real renderer when `CELINE_TEST_RENDERER` points to an isolated test instance. Discord delivery and model behavior use fixtures in the automated suite. Production caption quality and delivery depend on the configured model, Discord permissions, and destination policy.

[Rendered cat fixture](examples/excalidraw-cat.png) · [Rendered revision with a hat and green eyes](examples/excalidraw-cat-revised.png)

For a live-model check, set `CELINE_TEST_URL` to an isolated `celine_test` database, `CELINE_TEST_RENDERER` to its renderer, and `CELINE_TEST_LLM_URL` to a test provider's OpenAI-compatible base URL. Run `python -m unittest tests.test_visual.VisualPipeline.test_live_provider_draws_distinct_subjects`. Set `CELINE_TEST_DRAWINGS_DIR` to save the six previews for visual inspection. This check uses a simulated Discord transport.

Dense layouts can still need editorial cleanup. Editable uploads support basic shapes, text, arrows, lines, and freehand strokes. Embedded images, frames, links, and more advanced scene elements are outside that subset. A pixel reconstruction preserves visible relationships to the extent the configured vision model can interpret them.

## Action-dependent assessments

Migrations 009–013 add trials, per-actor observations and belief revisions, institutional reviews, strategy attempts, developmental revisions, and confidence evidence. Existing activities and experiences retain their recorded results. The scheduler uses the previously saved policy to replay elapsed time. Newly opened assessments use the causal trial protocol once the new policy takes effect.

At presentation, the scheduler stores the visible stimulus and the evaluator's state separately. At the decision boundary, the deterministic assessment policy receives only Celine's observations. Energy and attention set the inspection budget at presentation. The reasoning protocol scores a prediction, the attention protocol scores reported transitions against the sequence, and the uncertainty protocol scores a submitted probability using squared error. Feedback becomes available at completion. An interruption closes the trial. Assessments can run without a language model.

The institution's two reviewers score results under different policies. The scientific reviewer can propose an extended trial. The operations reviewer can spend the local day's capacity on that proposal. `institution_daily_capacity` accepts 0–2 and defaults to 2. The budget replenishes on the next local day. A funded offer can change a later scheduled assessment, and expires after three days. Matched follow-ups reuse the established stimulus and permit additional inspection effort. Completing a comparison records evidence that may leave its research question open.

Actors revise estimates using observations they have received by the decision time. Reviewers see private protocol results. Celine sees offer notices and learns about institutional reliability as offers are used or expire. The estimates are ordinal policy inputs with an evidence trail.

Strategy selection uses up to 24 earlier independent trials of the same domain and effort band, with a small prior and bounded exploration. A separate competence estimate updates after at least three independent trials and influences verification in subsequent uncertainty trials. Discretionary activities are compared on the same ordinal scale. The scheduler preserves protected blocks and ongoing discretionary sessions.

Significant completed assessments produce durable interpretation jobs. A retrospective appraisal receives the facts and needs recorded with the experience. It can be retained without triggering stale outreach or overwriting the current reaction. Assessment policy actions are labeled as deterministic and can be replayed after downtime. Research source selection receives the current unresolved question and its evidence. Dormancy follows consecutive uninformative attempts. New evidence that raises the same question can reopen it, and an exact quoted answer can advance the question. Contradictory evidence calls for comparison.

Reflection can assign importance from recorded consequences and goal evidence. Memory links with unresolved source dependence share one conservative update per proposition and relation. Independent supporting evidence can reactivate an important memory that has reached review time.

`python -m celine.admin inspect` shows assessment stages, reviewer choices, capacity, offers, strategy attempts, developmental revisions, and the interpretation backlog. The PostgreSQL test runner includes same-seed runs with and without institutional funding.
## Discord voice continuity

Discord voice shares the gateway, interpretation workers, PostgreSQL memory,
and calendar used by the participant's DMs. A session binds a validated Discord
guild and voice channel to the existing `(author, channel)` DM scope. A voice
turn is identified by a session and turn ID. The voice worker claims only that
session's rows and commits interpretation, appraisal, and memory through the
existing pipeline. Text workers continue serving text.

The gateway uses discord.py's voice gateway, DAVE keys, and Opus playback.
The pinned receive adapter maps authenticated speaking SSRCs to Discord users
and decrypts incoming DAVE frames before decoding Opus. The application
filters PCM by participant and channel occupancy, buffers at most 30 receive
frames and a bounded utterance, then resamples accepted audio for Faster
Whisper. Recognition can start speculatively during trailing silence and
continues through the cognitive pipeline after endpoint confirmation.
Segments from a validated outgoing response are synthesized on the
same CUDA executor. Synthesis of the next segment can run during playback.
Local packet send failures or a barge-in prevent a full playout receipt.
[Discord voice protocol](https://discord.com/developers/docs/topics/voice-connections) · [Pinned DAVE receive adapter](https://github.com/omarthailand2231/voice-recv-dave/tree/bd6e5e956d0ce626e6f7da234890891cba3e9b87)

The `voice_call` table stores the single live request, its canonical scope,
and source event, including the grounded intention and medium rationale for
autonomous invitations. Existing outreach, timing, and activity checks run
before the invitation is offered. The invitation advances to waiting only
when its DM receives an acknowledgment. A spoken opening uses the recorded
purpose and recent history without creating a synthetic participant turn.
The supervisor gates connection on private presence and world availability.
On restart it ends old active connections, expires abandoned voice turns and
retains still-eligible waiting invitations. Interrupted responses do not
enter confirmed dialogue history. See the [operator guide](discord-voice.md).

