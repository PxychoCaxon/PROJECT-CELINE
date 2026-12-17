# Subjective state and conversational decisions

**Scope:** cognitive state, appraisal, action selection and the provenance of later decisions. For current setup, see [operations](../OPERATIONS.md) and [cognitive runtime](cognition.md). The verification run near the end is historical.

The inbox and the background workers update the same versioned cognitive journal. PostgreSQL owns the current state, the event queue, and the decision used by dispatch. Existing records remain the sources for world facts, private experiences, appointments, evidence, and delivery receipts.

## Lifecycle

1. The bridge stores authorized messages under their Discord IDs. Intake respects protected activities and records attendance for existing commitments. A new message alone cannot switch the activity to conversation.
2. The inbox combines the message and attachment observations with current activity, needs, attention, existing concerns, shared history, and scoped recall. The existing interpretation request returns a proposed action with an appraisal and, for speech, a purpose and intended content. Scheduling and preference operations still require literal evidence and use their own validators.
3. The inbox compares private and participant state versions under row locks after inference. It then commits the transition, sets any engagement window, and inserts the linked outbox row in one transaction. When conversation interrupts a discretionary activity, the scheduler records the pause and resumes it if the original interval is still available.
4. Dispatch reads the decision and resolves its exact memory IDs in the authorized scope. It refreshes world and calendar facts, checks eligibility, and sends the selected purpose and points to the wording model. Validation checks that wording preserves the intended meaning and respects world facts and media coverage. Missing or superseded evidence cancels an unsent decision. A delivery retry keeps the same decision and the established nonce behavior.
5. Assessments, examined sources, evidence-linked belief revisions, goal and intention outcomes, dispatch outcomes, and completed reflection enter the durable queue. Recent experience appraisal uses current state and related beliefs. Delayed assessment appraisal uses the experience's recorded facts and needs and can retain a retrospective interpretation. A daily elapsed-time event supports decay and reconsideration. Unfinished events survive a process stop, and the world can keep advancing during a model outage.

When enabled, visual cognition adds evidence-linked drawing proposals to the same background queue. Discretionary drawing time affects attention and load, and the scheduler checkpoints remaining work around protected activities. A completed private drawing can enter the cognitive journal and nightly reflection. A separate sharing decision must pass through the existing intention and dispatch lifecycle. [Visual cognition setup and operating guide](cognition.md#visual-cognition)

## State and evidence

| State | Producer and use | Lifetime |
| --- | --- | --- |
| Attention and motivation | Appraisals set the current subject and why it matters. Both inform later interpretation. Private concerns can compete for a discretionary review interval. | 36 hours unless renewed by a relevant event |
| Affect | Appraisals can propose bounded changes in valence and activation. Current affect and existing physiological needs inform interpretation and engagement. | 12-hour half-life |
| Active recall | Selected memories and evidence-linked revisions are retained as scoped references. | Six references per scope for up to two days |
| Concerns | An unresolved question can survive the interaction or activity that caused it. Later evidence can resolve it. | Four entries per scope for up to 14 days |
| Autobiographical references | Significant completed experiences become available during future appraisal. | Four entries per scope for up to 30 days |
| Relationship | Tentative impressions are anchored to a specific participant/channel event. Explicitly stated facts retain their own memory provenance. | Four impressions per scope for up to 60 days |
| Prospective commitments and beliefs | Existing goal, intention, research question, memory, and evidence-link tables remain authoritative. | Existing per-record lifecycles |

Current values, exact recall, beliefs, episodes and participant impressions have distinct context allocations. Serialized context uses a character-count approximation because the server tokenizer can vary. Participant information is scoped by both user and channel. The private character state only ingests private simulation and public-source evidence. Erasure removes the participant's cognitive state and decision history together with the existing data. Completed cognitive events are retained for ninety days, with pending dispatch or cognitive work protected.

Late observations are recorded at their source time and committed at the actual processing time. They cannot replace newer attention or motivation, and any affect contribution is discounted by age. Processing failures back off without destroying the source. Model calls run outside cognitive and world row locks.

## Assessment follow-ups

Scheduled assessments record the versioned protocol, stimulus, conditions, submitted response, and feedback. Celine can select a private follow-up on a timed trial. The request reserves a matched trial through the existing goal system and expires after seven days. The later trial uses the same problem and difficulty with an additional unit of observation effort. Its score comes from its submitted response. The comparison records the earlier trial, its strategy and score, and the new result. This completes the comparison goal and leaves any unresolved research question available for further investigation.

## Deployment and inspection

Rebuild the application image and restart the existing gateway. Startup applies all outstanding migrations (currently through [015](../migrations/015_inference_attempts.sql)) with checksum validation and the existing advisory lock. [Migration 006](../migrations/006_subjective_state.sql) introduced the subjective-state schema. It adds the state, event, transition and assessment follow-up tables, activity pause fields, and the optional link from outbox to cognition. Existing outbox rows keep their earlier rendering path. Initialization can seed a recent verified private experience and otherwise starts without invented history. Existing goals, needs and memories are available through the regular queries.

The image includes [the versioned identity profile](../config/identity.v1.json). Its research setting, dispositions and voice derive from sections 1, 2 and 4 of the original card. Discord prompts use the relevant parts while the original stays available as the canonical reference. Subjective state has no independent environment flag; provider selection and the simulation's policy still follow [inference configuration](inference.md) and the [JSON reference](../config/README.md).

Run the existing `python -m celine.admin inspect` command in the gateway container to inspect the private state, event backlog, recent transitions and assessment follow-ups. Maintainers can trace a reply from `outbox.cognition_id` through `cognitive_transition` to `cognitive_event` and its source in the journal. Internal state is excluded from the public health endpoint and ordinary wording.

## Cost and evaluation

Semantic appraisal and communicative planning share the existing interpretation request. A typical reply uses interpretation, wording, and validation. Greetings now participate in appraisal; a silent action avoids wording and validation. The deterministic cognitive worker makes no extra model calls. Selected autonomous activity appraisals use the existing budgets and optional routing. The compact profile lowers static prompt size, while additional database reads retrieve separate memory functions. PostgreSQL and fixture timings do not predict production model latency.

`python tools/test.py` covers migration, interruption and resumption, counterfactual conversations, evidence-linked beliefs, participant scope, four days of independent activity, and replacement-container recovery. The 30-day fixture records delivery counts and budgets along with cognitive actions and linked replies. The fixture for “what stayed with you today?” sees the same message after different assessment experiences. Its intended content changes with persisted attention. The handoff fixture selects a semantically retrieved memory and verifies the renderer receives it after worker recreation.

The fixture evidence establishes the causal path and persistence. Conversational naturalness, identity fidelity, latency on the deployed model, and a blinded comparison of the architectural variants still require live-model evaluation.

### Historical verification run

These figures describe the original migration-006 implementation, not a test run of the current repository.

The disposable PostgreSQL 17 run passed 63 unit and integration tests and recovered a committed reply, a reading checkpoint, a future appointment, and a partial reflection in a replacement application container. Ruff and Python compilation passed. The model endpoint failed discovery from the host and timed out from the application image, so live evaluation produced no transcripts.

| 30-day fixture | Seed 17 | Seed 83 |
| --- | ---: | ---: |
| Cognitive transitions | 152 | 147 |
| Delivered replies linked to a cognitive decision | 13 | 10 |
| Nonreply deliveries | 4 | 2 |
| Metered model calls in the previous architecture | 97 | 81 |
| Metered model calls in the revised architecture | 96 | 81 |
| Duplicate receipts, unsupported source links, or daily budget violations | 0 | 0 |

In the earlier runtime, message intake could interrupt reading before the message had been interpreted. In the revised resumption fixture, receipt leaves the reading activity in place. A later decision to engage starts conversation and records the reading pause. The scheduler resumes the reading before its original window ends and records the earlier activity ID. The restart fixture separately verifies that the preserved decision and evidence reach the renderer in a replacement process.

### Changed modules

- New state ownership in `celine/mental_state.py`, an additive migration in `migrations/006_subjective_state.sql`, and a source-traceable profile in `config/identity.v1.json`.
- Runtime integration in `app.py`, `engine.py`, `workers.py`, and `admin.py`.
- Interpretation, recall, and rendering changes in `cognition.py`, `contracts.py`, `grammar.py`, `knowledge.py`, `language.py`, and `memory.py`.
- Autonomous appraisal, assessment follow-ups, and consolidation changes in `autonomy.py`, `experience.py`, `reflection.py`, and `world_experience.py`.
- New causal regression tests in `tests/test_mental_state.py` and updated coverage in `tests/restart_fixture.py` and `tests/behavioral_evaluation.py`.
