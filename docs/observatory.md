# Cognition Observatory architecture

**Scope:** read API, runtime observation, privacy and coverage boundaries. For installation and key management, see the [operator guide](operator-guide.md). For the historical test record, see [Observatory verification](observatory-verification.md).

## Ownership and deployment

The existing aiohttp gateway on 8971 owns the HTTP lifecycle. PostgreSQL is authoritative for the simulated world, relationships, retained documents and durable job states. The process owns active Python execution, provider clients, presence and voice. No observatory migration, second database, browser worker, shell command, model call or outbound integration is required. The checked-in modules in `celine/observatory/static` are the deployable browser assets. Native modules, SVG, semantic HTML and system fonts keep this feature independent of the renderer's Node dependencies. The Docker source stage includes them for both gateway variants. The renderer remains on its internal network. Compose retains the read-only root and config mounts, secret volume and host loopback publishing.

The original verification workspace had no Git metadata; that historical limitation and its baseline are recorded in [verification](observatory-verification.md). The current architecture is maintained in this guide.

## Runtime inventory

Startup loads World, the character card and language policy, opens an asyncpg pool of 1–10 connections, verifies checksummed migrations under lock 797001, creates the Discord bridge, provider clients, optional voice and renderer, and mounts HTTP. The leader owns 797000 and runs voice recovery before workers. Gateway login and history reconciliation run together. After failure the client is closed and replaced. Presence projects desired activity every two seconds. Voice has its own supervisor, admission, capture, recognition and speech lifecycles. Rendering uses a separately sandboxed process. The observer never joins a call, plays audio, fetches an article, opens Discord or invokes the renderer.

Workers take session locks covering external I/O and release them before sleeping. Busy work can poll again after 50 ms. Lock failure skips work. An exception backs off by the lesser of 10 seconds or interval plus one. Cancellation propagates. The read layer uses none of these locks. The browser closing affects only HTTP streams. Existing delivery, idempotency, budget, queue and model validation remain in the runtime.

| Worker | Lock | Nominal delay | Decision and external effect |
| --- | --- | --- | --- |
| Heartbeat | 797002 | heartbeat_seconds | Advance batches, settle appointments, process assessments, poll opportunities after catching up, expire observations and prepare presence |
| Inbox | 797003 | 1 s | Group eligible messages, construct scoped context, interpret, validate versions and apply a world action or defer |
| Dispatch | 797004 | 1 s | Check authorization, timing, commitments, evidence and retries before Discord delivery. Lost acknowledgements can remain uncertain |
| Autonomous jobs | 797005 | 2 s | Lease due journal work, gate by optional models and budgets, checkpoint, complete, defer or fail. Includes RSS, YouTube, web, summary, reflection, review, interpretation and drawing decisions |
| Provider health | 797013 | 30 s | Evaluate configuration, retry deadlines and RSS feed health or probe discovery |
| Cognitive journal | 797012 | 2 s | Apply eligible consequences, elapsed-time decay and retention under version checks |
| Visual cleanup | 797017 | 900 s | Expire unpinned content under retention and capacity policy |
| Renderer | 797014, 797016 | 2 s | Configured concurrency, claim work, request isolated rendering, validate and store or retry |

An inbound Discord message can trigger optional media acquisition and an existing forwarding webhook. Reading can update interests, form questions, revise goals or motivate outreach. A question origin can be a memory or an event. A durable intention can move through pending, deferred, executing, fulfilled, cancelled, expired, abandoned or uncertain states. PostgreSQL triggers keep outbox outcomes and transitions aligned. Assessment actors see observations according to availability. Evaluations can lead to institutional reviews and offers, trials, revisions and evidence. World time is a cursor, distinct from host wall time. No measurement in this product establishes consciousness or human psychological traits.

## API v1

The public shell serves a fixed asset allowlist. All reads below require a bearer key. POST reads take JSON objects to avoid placing text searches and credentials in URLs. The existing application limits bodies to 2 KiB. JSON responses are capped at 2.5 MB. The server uses a single additional pool slot at a time with a one-second acquisition timeout, two-second local statement timeout, four-second operation budget and read-only repeatable-read transactions. A gateway-wide rolling limit allows 120 authenticated requests per 10 seconds and blocks after 20 bad attempts in 30 seconds. See [access and operating instructions](operator-guide.md).

| Route under /api/v1 | Request | Result |
| --- | --- | --- |
| POST session | empty | role, catalog of available projections and health |
| POST snapshot | empty | current activity and world time, health, owner-only needs, presence and recent journal records |
| POST records | table, optional key array, view, match, q, from, to, cursor | rows, opaque next cursor, links on detail and retained interest updates when relevant |
| POST neighbors | id, depth 1–3 | explicit memory edges, up to 24 nodes and at most 40 candidate edges per round |
| POST ledger | optional page, table, q, minimum, from, to, global, cursor | up to 24 dated entries with source and composite key. Global search widens sources |
| POST coverage | table | exact count, storage bytes and recorded time bounds where applicable |
| POST operations | empty | queue counts, earliest times, daily model limits and aggregate inference-attempt accounting, including estimated hosted expenditure and reservations |
| POST settings | empty | runtime key, source, category, value and type. Secret integration values are presence-only |
| POST asset | table visual_revision, id, format png or scene | retained PNG within the configured cap or sanitized editable JSON |
| GET live | optional Last-Event-ID | authorized server-sent events, maximum eight sockets |

Unknown projection names and fields cannot become SQL identifiers. Fields are frozen in `fields.txt` and mapped to keys and times by `catalog.py`. Values use asyncpg parameters. Lists omit large detail fields. A detail lookup resolves visible catalog foreign keys in both directions plus selected explicit references. Expansion limits are 48 relationship probes and ten targets per probe. Correlation groups are separate from event causes. The UI marks revisited records and never recursively fetches an entire graph. Missing links may mean absence, erasure or older instrumentation. Ledger timestamps represent the particular source field, including last update on mutable records. A journal action and the entity it changed can both appear. Counts are retained rows, not unique causal chains.

## Live and historical boundaries

The context-local registry starts a span only when work reaches a marked boundary. It records stage names, monotonic offsets, wall time, status and an optional numeric job reference. Empty checks just refresh one worker slot. It holds 80 finished runs of up to 48 stage entries and 100 warning/error occurrences in process memory. It persists neither raw payloads nor stdout. Returned means handler return, including handled failures or retries. Consult the committed row for the durable outcome. Nested calls can resume a stage. Timings measure distance to the next observed boundary. A process crash loses the ring. A changed instance ID discards stale runs. A disconnected browser labels live state stale.

One fetch stream per tab coalesces registry revisions every 250 ms with ten-second heartbeats, four-second write timeout, bounded replay on a matching cursor and reset outside the ring. The client deduplicates IDs, aborts stalled streams and reconnects. It rereads the committed snapshot after observed work and refreshes selected unfiltered views. Paused filters and inspectors are point-in-time reads. The visit digest uses a browser-local timestamp and retained record times. It cannot detect a backdated write with an older record time. There is no full event sourcing.

## Configuration, privacy and retention

World merges cognition JSON followed by world JSON and effective timezone and visual overrides. The character loader uses the packaged verbatim card. The packaged identity JSON supplies task-specific prompt fields in `Character.for_task`; the Observatory configuration projection does not expose its contents. Language, voice and bridge read environment settings. The voice overlay supplies device and speech parameters and mounts a model cache. Database credentials come from the dedicated read-only login volume in bundled mode, or from DATABASE_URL or the existing login volume in explicit external mode. Database data and credentials, external networks, audio checkpoints, model servers, webhook receivers, Discord history, host logs and backups have separate lifecycles.

Owner access crosses private, participant and conversation scopes deliberately. Scope fields remain visible, and lower roles receive no participant record views. Masking is a request-level downgrade. The gateway checks Host, Origin and fetch metadata. It sends no CORS grant, disables caching, forbids embedding and limits scripts and styles to packaged files. Text is escaped, provider URLs are inert, and credentials, credential-like fields, known environment secrets and URL queries are scrubbed. A filter cannot identify every secret someone manually types into arbitrary natural language or a drawing. Treat owner exports as confidential. No generic download path exists.

The existing forget command acquires worker locks, deletes scoped records and resets affected checkpoints. An empty PostgreSQL notification after commit tells attached observers to discard loaded data and reread. Failure to notify cannot roll back erasure. Refresh disconnected browsers manually. No new search index, durable trace store or private browser cache was added. Existing browser navigation history and external exports need separate management.

## Data coverage matrix

The catalog covers retained records introduced by migrations 001–014 without backfill. Migration 015 additionally supplies inference-attempt accounting to the aggregate Operations endpoint; individual inference attempts are not a catalog record view. Each named source has a record view and scoped JSON export except the deliberate exclusions. Owner access is required except for the four diagnostic tables, which also permit a diagnostics key. A persistent source has no additional observatory expiry. Existing parent deletion, supersession, runtime cleanup and scoped erasure continue to apply.

| Page | PostgreSQL sources | Coverage and lifetime |
| --- | --- | --- |
| Overview / World | world, activity | Current needs and cursor, schedule, reasons and interruptions. Mutable singleton and retained activity history. Replay policy internals excluded |
| World | commitment, incident | Calendar evidence and disruption. Participant erasure can clear reservations |
| World | world_actor, world_observation | Policy versions, actor-specific availability and reliability. Observation follows event lifetime |
| World | research_protocol, institutional_budget, institutional_review, institutional_offer | Domain policy, capacity, choice and offer use or expiry. Expired offers may remain recorded |
| World | assessment_episode, assessment_action, assessment_followup | Trial status, submitted work, evaluation, actor actions and questions. Hidden trial state excluded |
| Cognition | cognitive_state, cognitive_event, cognitive_transition | Mutable per-scope state, journal, changes and recalled IDs. Processed events subject to 90-day cleanup and delivery pins, stale pending participant events subject to seven-day cleanup |
| Cognition | decision_trace, reflection_segment | Selected versus preferred actions and scoped intermediate summaries. Segments are deleted at finalization. Job checkpoints live in event |
| Memory | memory, memory_evidence, memory_link, preference | Facts, original memory confidence, inferred status, direct evidence, links and outreach policy. Embedding vectors excluded |
| Memory | memory_provenance, epistemic_proposition, epistemic_evidence, epistemic_revision, belief_exposure, memory_abstraction | Source excerpts and parent memories, current proposition confidence, assessments, revision history, delivered practical claims and tentative mechanisms. Owner access only |
| Curiosity | interest, research_question, research_evidence, investigation_attempt | Current weights, recorded interest.updated events, question depth and sources. Status may change or become abandoned |
| Curiosity | discovery_motivation, experience | Personal reasons, outcomes and interpretation. Evidence and participant erasure can remove dependent material |
| Curiosity | media_item, media_encounter, media_stage | Provider metadata, selection and per-opportunity outcomes. A stage can be overwritten. Acquired content may be partial |
| Intentions | intention, intention_transition, goal | Lifecycle, eligibility history, parent goals and progress. Outbox trigger records changes. Scoped erasure and parent cascades apply |
| Development | strategy_attempt, development_revision, confidence_evidence, world_belief_revision | Domain trials, observed changes and historical confidence adjustments. Current proposition revisions are in Memory |
| Communications | inbound, outbox | Retained text, retries and delivery. Temporary observations expire after working_days. Attachment payloads and receipt arrays excluded |
| Communications | conversation_thread, checkin, voice_call | Expectations, previous state, check-in evidence and voice lifecycle. No new audio retention |
| Artifacts | visual_artifact, visual_revision, visual_evidence, visual_render_job | Specification, scene, PNG, revisions and render status. Excludes lease credential. Defaults of 90 days for artifacts and 45 for old revisions, subject to storage cleanup, pins and erasure |
| Diagnostics | feed_health, media_provider_health, daily_usage, runtime_counter | Latest health, daily counters and usage. No retrospective availability inference |
| Ledger | event | Historical events, causal parents, correlations, scheduler work, checkpoints and outcomes. Legacy nulls preserved. Dedup implementation key omitted |
| Excluded | provider_cache, celine_migration, topic_edges | Expiring provider cache, checksum registry and derived SQL view. Explicit underlying links are available through Memory |

## Process coverage matrix

Each identifier opens a version 1 diagram at `#Processes/identifier`. The source modules below are under `celine/`. The stage column describes live coverage. Earlier history is limited to retained evidence in the last column. Exceptions at worker boundaries enter the ring when enabled. Ordinary branch outcomes can be recorded separately.

| ID | Implementation | Stage coverage | History and failure evidence |
| --- | --- | --- | --- |
| heartbeat | app, engine | advance, opportunities, presence | activities and events, failed transaction rolls back |
| activity | engine, autonomy | inside advance | selection reason, interruptions, competing choices when retained |
| inbox | workers, language | receive, context, recall, interpretation, model wait, validation, integration | inbound, decisions, retry and expiry |
| recall | knowledge, memory | optional inbox recall boundary | transition memory IDs, historical candidate scores unavailable |
| consolidate | memory, knowledge | inside integration | retained evidence, links and corrections |
| cognition | mental_state | appraisal and lock | event queue, versions, changes and retries |
| experience | experience | lease, job kind, checkpoints, provider stages and finish | durable job, deadline, failure and retry policy |
| interpretation | experience | experience.interpret and model wait | experience, evidence and outcome |
| discovery | experience, media | recorded stages and public acquisition wait | media_stage, rejection, partial coverage |
| intention | intentions, migrations 005–007 | within parent workers | transition triggers and last recorded reason |
| goal | goals, experience | goal.review and model boundary | review, progress and status |
| outreach | checkins, workers | dispatch eligibility and defer | constraints, decision trace and outbox |
| reflection | reflection, experience | extract, synthesize, select, associate, checkpoint, finalize | checkpoint, temporary segments, retained results |
| assessment | assessment, institution | inside advance | episodes, assessment actions, interrupted status and review |
| strategy | trial_learning | inside assessment | attempts and revisions, insufficient evidence may yield no revision |
| outbox | workers, bridge | eligibility, wording, model wait, delivery and receipt | sent, expired, retry or uncertain outcomes |
| voice | voice_calls, discord_voice, speech_turns | live status and turn state only | calls, transitions and supervisor errors |
| render | visual, visual_store | claim, renderer wait, store or failure | revision and render retry state |
| recovery | workers | worker cancellation and exceptions | retained queues, process-only diagnostics |
| retention | visual_store | cleanup boundary | surviving artifacts only |
| provider | experience | switches and probes | current provider and feed rows, retries |
| startup | app, db, voice_calls | architecture only | health, stdout and recovered durable work |
| gateway | app, bridge | connection status and diagnostic errors | reconciliation outcomes and persisted messages |

The diagrams summarize source control flow. Static diagrams can represent mechanisms that have no individual replay. Unobserved branches are left unmarked. Additional implementation and acceptance limits are in [verification](observatory-verification.md).
