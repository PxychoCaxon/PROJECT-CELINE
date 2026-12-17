# CELINE behavioral investigation

**Historical investigation — 14 December 2026.** This preserves the original incident evidence, repair inventory, test results and proposals. It is not a current deployment report, and the ranked proposals are not promises of implemented features. For current behavior see [cognitive runtime](cognition.md), [operations](../OPERATIONS.md) and [voice](discord-voice.md); for later verification see [inference release verification](release-verification.md). Commands below refer to the original isolated investigation environment and must not be copied into a live installation without adapting the deployment mode.

14 December 2026 · Windows workspace and Docker deployment · Asia/Kolkata

## A. How behavior reaches the participant

The gateway runs a persistent simulation. A database leader lock protects the world, separate advisory locks serialize workers, and inference runs outside most state transactions. The language endpoint proposes structured data. Python checks the proposal, stores an action and later verifies an outcome. Discord receives only what survives these steps.

| Components | Inputs and outputs | Where the result matters or is underused |
| --- | --- | --- |
| app, world, engine, autonomy | Local routine, needs, commitments and goals select timed activities and schedule events | Presence describes an intended activity. It can diverge from what a reading worker actually examined. |
| bridge, temporal, memory | Allowlisted gateway events become durable inbound records, conversation expectations, bursts and a scoped snapshot | The same snapshot builder supplies autonomous wording. A blank outbound body used to break visual recall. |
| language, grammar, model_output, cognition | Messages, evidence and identity become structured decisions, wording and a separate verdict | A grammar can make a valid action impossible. An optional appraisal failure used to invalidate the entire conversation. |
| mental_state, self_state, knowledge, reflection | Versioned cognitive events, facts, evidence links, appraisals and decay become attention, concerns, accessible memories and summaries | Knowledge has provenance. Recalling it does not establish that it was ever shared. |
| media, experience, vision | Feeds, searches, captions and attachments become bounded observations, coverage, source records and interpretations | A title, an excerpt and a transcript justify different claims. The model previously assessed social purpose before seeing participant relevance. |
| goals, decision, intentions, checkins | Questions, assessments, remembered projects and discoveries become evidence-backed choices and durable intentions | The outbox trigger tracks delivery. A failed attempt can leave a genuine intention unfulfilled. |
| assessment, trial_learning, institution, observation, world_experience | Controlled tasks, strategies, resource constraints and visible results produce experience and development records | These allow investigation of why performance changed, beyond a running score. |
| visual, visual_store, renderer | Scoped source and semantic specification become revision, render job, PNG and editable scene | Recall supplies context. Only a pinned delivery can send the artifact. |
| workers, bridge, voice_calls, discord_voice, speech_turns, speech | Eligible work becomes a nonce-protected Discord request or a supervised audio session | A text receipt, an attachment receipt, an encrypted voice connection and completed playout each prove different outcomes. |

The feedback system is strongest between database records. It is weakest at the transitions between a model response and an authorized action, and between an action and what CELINE says happened. The failures have different immediate causes. The clearest cross-subsystem defect was that enabling drawings broke unrelated autonomous wording.

## B. Evidence and repairs

### Conversation and artifacts

There is no Git repository in the supplied tree. Before editing, hashes of the deployed language and worker files matched the workspace. A local Docker image with an earlier-looking implementation of language.py accepted recovered drawings without the newer show/revise verdict, and lacked the retry without visual context. Its ancestry and date relative to individual messages are unproven.

Of 52 retained sent replies, ten contained the clarification. All ten had two inbound attempts, zero outbound retries and no social origin. Three sent rows referenced the same single flowchart revision. That proves repeated delivery of the same revision. The records alone do not classify each resend as unwanted.

On 7 December the 03:35 UTC turn followed this sequence in the gateway logs and records.

1. The gateway persisted the authorized message. Workers.inbox batched it, selected scoped history, recalled the drawing and requested interpretation.
2. At 03:47:30 inference completed after about 718 seconds. The visual proposal failed validation. Another interpretation completed 54 seconds later, followed by InvalidModelOutput.
3. The retry again logged invalid visual intent and a second inference. At 04:01:25 the inbox enqueued the literal clarification. It skipped the regular social decision, render job and wording pass. The outbox delivered that text successfully. The 04:09 turn followed the same pattern.

The raw provider answers were not retained. The exact invalid field is unknown. No parser failure was logged for those completions. The timing supports a schema or proposal failure after generation. It does not prove the previous agent caused all ten failures. Some predate the current container's logged sequence. No evidence implicated a leftover tool result, concurrent renderer or a Discord retry in these ten replies.

**Both clarification paths** are in workers.py. Previously any ValueError in inbox perception, recall, interpretation, planning or appraisal on attempt two or later could enqueue it. The repaired branch is limited to InvalidModelOutput. The other path handles a wording ValueError on a retried plain reply without an intention or cognitive decision. An attached drawing has a version-specific response. Timeouts, connection errors and delivery failures have separate retry paths. A genuinely empty or ambiguous model answer can still fail validation and eventually require clarification.

KoboldCpp allowed omission of cognition on ordinary turns even when the application required it, and exposed visual actions during the supposedly visual-free retry. grammar.turn now requires the cognition structure and limits the available action branches to the current context. Background JSON requests use an object grammar and still pass their individual validators. language.interpret isolates malformed memory proposals, unknown intentions and invalid appraisals. A validated ordinary turn can use the normal grounded wording and verdict path without committing rejected cognition or opportunistically selecting a different intention. An invalid action cannot authorize a side effect. The existing visual confirmation and history-free-of-artifact retry remain in place.

The lifecycle is a scoped artifact, numbered revision, render job, readiness, outbox pin and attachment receipt. A sent row is excluded from future dispatch. Revising creates a new revision with a previous-version check. Showing an existing drawing requires a fresh request and confirmation. Retention and authorization still apply. There is no global attachment slot to clear.

### Why autonomous messages were absent

The deployment had proactive contact enabled, an authorized DM history and no stored opt-out. The retained thread was closed. There was one expired ASK_QUESTION and no queued discovery. The sole check-in accumulated 179 TypeError retries. A read-only replay against the original row reproduced memory.context calling visual.recall with None, which failed at query[:500]. A pending outbox body exists as SQL NULL, so dict.get with a default did not help. The fix passes the already normalized topic string. The same row now builds a bounded snapshot with one recalled artifact. No expired message was reactivated.

The dispatcher reevaluates authorization, quiet hours, thread state, pending input, activity, evidence, time since contact, topic cooldown and unanswered outreach. A priority-ordered intention receives a nonce and becomes fulfilled only after acknowledgment. A definite rate limit can retry. An ambiguous delivery of proactive content becomes uncertain to prevent accidental duplication.

The existing policy allows two initiations per local day, at least four hours apart, with a 48-hour same-topic cooldown and quiet hours from midnight to 08:00. Two unanswered older contacts trigger backoff. These settings and all budgets remain unchanged. Silence remains appropriate during protected activity, after opt-out, or in the absence of a worthwhile reason. A daily rate cannot be inferred from scripted model judgments.

### Research, game theory and YouTube

The database contained 363 read activity intervals, 244 labeled with game theory. These are intervals, not hours or completed articles. Of 291 RSS records, 12 were examined, eight on evolution and four on game theory. One of four web records was examined, on game theory. All 13 examined records had distinct titles and fingerprints. Similar claims across sources remain possible. There were 12 RSS memories, five memory links, two open questions and one exhausted question. Six retained media experiences had interpretations. Retention windows and schema history differ between tables.

Migration 004 seeds game theory and evolution at 0.9. Their observed weights remained at that initial value. The discretionary chooser ranks open questions ahead of interest weight and recency. The reading worker samples interests, favors live questions, filters encounters and may decline all candidates. A provider health probe also uses a fixed cooperation query. It is separate from reading. The pattern is consistent with a persistent scheduling preference and limited completed research. It does not establish runaway learning or repeated reading of the same article. The chooser now aligns question age and recent-encounter exclusions with source selection. It does not impose diversity.

Comprehension and retention preserve source key, URL, title, coverage, note, reaction and evidence. The question path can add support or contradiction, revise confidence, open a goal or exhaust a thread. Six recorded evaluation checkpoints preferred continued reading. One included a practical sharing purpose and discussion desire of 0.50, below the previous 0.55 gate. A private motivation existed without any discovery intention. Participant interest now enters appraisal as a scalar match, keeping private text out of the research record. Continued reading with a named purpose and desire of at least 0.50 can also qualify if the configured weighted utility threshold of 0.60 is reached. Its novelty, repetition and relevance inputs matter. This does not retroactively qualify the historical item.

YouTube search was enabled and configured. Eighteen stored YouTube candidates and zero examined autonomous videos distinguish acquisition from understanding. Of 16 opportunities with stage records, 11 returned no candidates and five acquired some. Two selections recorded all candidates ineligible. There was also a YouTube memory, which alone cannot establish autonomous viewing. Existing media.YouTube.discover, captions, Experience.read, queue_discovery, Workers.dispatch and Bridge.deliver already form the reverse pathway. User-supplied links still use Experience.perceive and YouTube.shared. No new service was added.

For discoveries the application supplies the examined URL and checks model links against it. Wording is asked to express the connection and leave links to the application. The verdict checks source claims. Transcript coverage now rejects common first-person viewing claims. A verdict is still a model judgment, not formal proof that every paraphrase or bibliographic detail is correct. Search results, excerpts and captions grant no visual access.

### Discord voice

The gateway's voice supervisor reported idle, voice enabled. No voice_call row existed. In particular there was no recorded connection failure to attribute to permissions or CUDA. The deployed KoboldCpp turn grammar had no production for voice_request, even though validate, the DM worker and DiscordVoice.request supported it. The wording model could still agree. That is a demonstrated dispatch barrier on this route.

The grammar now allows a join or leave proposal with literal evidence. A narrow cue can nominate an omitted request for the same independent yes/no authorization. A cue alone cannot connect. Accepted requests bypass speculative wording and receive a state-specific acknowledgment. Waiting explicitly means an attempt is conditional. A terminal failure or expiry updates a pending reply or queues one short-lived correction. The language guard also rejects common unsupported connection claims outside live audio.

The supervisor uses the configured guild/channel and checks View Channel, Connect and Speak. Only the authorized participant and bot may be present. The bot waits for private presence and an eligible world state, then checks connection, encryption, channel membership, mute/deaf state, speech initialization and receiver setup before committing connected and opening audio. Transport failures back off with a four-failure limit. Leaving or a privacy change ends the session. Existing DAVE, Opus, CUDA speech, interruption and scoped memory paths were retained. The gateway needs the voice Compose override and its speech cache. An idle supervisor alone does not verify a real handshake, usable weights or end-to-end audio.

## C. Change inventory

| File | Change |
| --- | --- |
| celine/grammar.py | Context-specific turn alternatives, required appraisal structure, voice request syntax and object grammar for other structured tasks |
| celine/language.py | Proposal isolation, confirmation of missed call requests, source and action checks, invalid-field diagnostics, defensive usage handling |
| celine/contracts.py | Explicit marker for a turn that must proceed without a validated plan |
| celine/workers.py | Keep unplanned turns and action acknowledgments separate from optional intention selection, narrow the inbox clarification condition, refresh voice status under the delivery lock |
| celine/memory.py | Reuse normalized topic in visual retrieval |
| celine/voice_calls.py | Deterministic call status and bounded failure reporting tied to the originating DM |
| celine/autonomy.py | Exclude dormant question priority and recently encountered candidates when choosing reading activity |
| celine/experience.py | Supply relevance before appraisal and use existing utility for motivated continued reading |
| tests/test_protocol.py, test_visual.py, test_cognition.py, test_discord_voice.py | New protocol, lifecycle, virtual-time, HTTP boundary and voice supervisor regressions |

No migration, identity edit, memory reset, credential change, new integration, new polling loop or daily generation job. The relevance lookup is local SQL. The extra voice confirmation runs only for an apparent action. Existing validation and inference budgets remain in force.

## D. Verification

The host Python executable was inaccessible. Tests ran under Python inside Docker with a disposable PostgreSQL 17 database, fresh schemas and a separate renderer. The test stack used a shared network namespace with no external network. No test used production Discord credentials. The live database checks used read-only transactions.

| Check | Observed result |
| --- | --- |
| Pre-change suite | 122 discovered, 119 passed, three skipped without renderer or model |
| Final built voice image | 132 tests in 66.182 seconds, 131 passed. Only test_live_provider_draws_distinct_subjects skipped because a live test inference endpoint was unavailable. The renderer integration tests ran. |
| First integrated run | One failure in test_malformed_wording_delivers_clarification. The initial change caught only InvalidModelOutput during wording. Restored the existing ValueError contract around render, outside the invitation selection block. Original assertions retained and passed on rerun. |
| Original check-in, old and new images | Reproduced TypeError in recall, then built and packed the same row successfully in the candidate, with one artifact. No send or state update. |
| Renderer integration | Real renderer, PostgreSQL, scripted inference, fake Discord. Ordinary message, flowchart, unrelated question, reference, revision, topic change, three-message burst, reopened connection and worker. Attachment counts 0, 1, 0, 0, 1, 0, 0, 0. Revision two contained the requested node change. Separate existing tests verified editable Excalidraw and PNG output. |
| Source pipeline | Scripted RSS and YouTube search, caption fetch and judgments. Two eligible sources competed, a simulated rate limit preceded a worker restart, and the two distinct URLs were delivered over three days. Repeat queue attempts were rejected. A separate test reached Bridge.deliver with a mocked HTTP session and checked the DM destination, no reply reference, exact source and persisted receipt. |
| Five-day replay | With an established DM, four motivated opportunities and one private day, daily sends were 1, 0, 1, 1, 0. The last was deferred for unanswered outreach. This is a conditional test, not a measured production rate. |
| Thirty-day seed 17 | With scripted intermittent participation, 13 replies, two discoveries and two experience initiations, six private discoveries, no duplicate receipts, unsupported links or budget violations. Without any participant history, zero deliveries, 30 assessment episodes, two research threads and nine private actions. The latter run tests absence of a destination. The five-day replay tests an existing participant going quiet. |
| Restart fixture | Separate prepare and recover containers restored conversation, voice memory, reading, reservation and reflection. |
| Controlled voice | Simulated Discord connection and audio dependencies with the production supervisor and database. Verified waiting, private presence, encrypted readiness, persistence across a tick, leaving, a second join, timeout, reconnecting and a terminal permission failure. No occupied channel or real Discord account was used for tests. |
| Live service limits | Gateway and renderer were healthy. The configured model endpoint refused a connection from the gateway, then timed out on later model-list probes including a 20-second aiohttp request. Retained logs included 652 experience connection retries. Ten-day usage totals showed 95 failed discovery requests of 110, 50 decision failures of 59 and 46 experience failures of 55. The counters measure request completion, not all subsequent schema errors. The cause on the model host is undetermined. |

### Reproduction commands

The essential Docker commands are shown below with disposable example names. Run from the project directory with the same Docker context. The temporary database has no host port. The last test needs its own fresh database when repeated.

```powershell
docker compose ps
docker build --target voice -t celine-world:verified-candidate .
docker run -d --rm --name celine-audit-pg --network none --tmpfs /var/lib/postgresql/data -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=celine_test postgres:17
docker run -d --rm --name celine-audit-render --network container:celine-audit-pg --shm-size=256m -e CELINE_VISUAL_ENABLED=true celine-renderer:local
docker exec celine-audit-pg pg_isready -h 127.0.0.1 -U postgres
$testArgs = @('run','--rm','--network','container:celine-audit-pg','-e','CELINE_TEST_URL=postgresql://postgres@127.0.0.1/celine_test','-e','CELINE_TEST_RENDERER=http://127.0.0.1:8080','celine-world:verified-candidate','python','-B','-m')
docker @testArgs unittest discover -v
docker @testArgs tests.behavioral_evaluation --counterfactual --seed 17
docker @testArgs tests.restart_fixture prepare
docker @testArgs tests.restart_fixture recover
docker stop celine-audit-render celine-audit-pg
```

During investigation the baseline used the original voice image with source mounted read-only. The restart fixture used two new application containers and the same isolated database. Docker logs were aggregated by event and error type. Production queries grouped outbox reason, state, attempts, intention status, media coverage, question progression and delivery receipts. No private dialogue, secrets or raw model responses are included here.

### Deployment and outstanding dependency

The preflight found matching Compose settings, no pending inbox or outbox work, no active call and no rendering job in progress. The previous image was retained locally as `celine-world:pre-repair-2e753fa54e36`. The tested image was tagged `celine-world:voice` and deployed with `docker compose -f docker-compose.yml -f compose.voice.yml up -d --no-deps --no-build --wait --wait-timeout 120 celine-discord-gateway`. Docker reported reuse of the pre-existing database login volume. The renderer remained running. Post-deployment source, identity, configuration and migration hashes matched the workspace. The database still contained 55 inbound rows, 33 memories and one drawing. The gateway, scheduler and database checks passed, with voice idle.

The gateway health check does not test inference. The host had a Python listener on the configured local IPv4 address and port 5002. GET /v1/models timed out both inside the replacement gateway and from the Windows host, including an unrestricted host check. A listening socket is insufficient to establish that the model has loaded or that completions work. The listener is outside the two-service CELINE Compose project. Its launch configuration and health were not established. It was not terminated or reconfigured. The next live prerequisite is a responsive OpenAI-compatible model service at CELINE_LLM_URL. Once that is available, verify a synthetic interpretation and verdict before measuring real daily initiations. A designated private test channel and participant are required for a live call.

## E. Behavioral expectation and limits

An ordinary turn can survive a bad optional appraisal and still receive grounded wording. A previously delivered drawing remains available for reference, revision or an authorized resend. The assistant can now originate a sourced message with drawings enabled. It still needs a reachable inference service, an authorized DM history, a communicative purpose and a permitted delivery opportunity. The software can deliver one or two on a worthwhile day. A quota would erase the distinction between interest and obligation.

Voice requests now have an executable proposal and a truthful waiting state. Joining still requires the participant in the configured private channel. A real voice connection, real outbound Discord delivery, live caption retrieval and natural language quality after repair remain unverified. Do not infer those outcomes from the test doubles. No designated live test destination was supplied.

## F. Ranked proposals for approval

None of the following has been implemented. Estimates assume one engineer familiar with the project and include regression tests. The scores are engineering judgments on a five-point scale. A higher economy score means lower expected cost.

| Rank | Proposal | Leverage | Behavioral significance | Originality | Practical value | Economy |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Remember which conclusions the participant actually heard | 5 | 5 | 4 | 5 | 5 |
| 2 | Choose evidence that could change her mind | 5 | 5 | 4 | 4 | 4 |
| 3 | Test her own explanations for performance changes | 4 | 4 | 5 | 4 | 3 |

### 1. Remember which conclusions the participant actually heard

**Behavior.** CELINE notices when a claim she communicated has since changed. She can correct it, qualify it or decide the change is too small to mention. For example, after telling the participant that repetition supported cooperation, she sees contrary evidence under a known final round. A later conversation could begin with “i left something out last time. did they know when the game ended?”

**Mechanism.** At successful dispatch record the specific evidence-backed propositions actually expressed, scoped to recipient and channel. Link them to the sent event and original memory versions. Use the existing outbox receipt and decision points, not the entire set of memories retrieved for wording. When reflection or research adds a CONTRADICTS edge or supersedes a fact, compare the revised proposition with the last delivered one. Reuse the ordinary social decision, expiry and cooldown path. Uncertain delivery never establishes shared knowledge. A receipt establishes delivery, not agreement or comprehension.

**Why first.** The system already tracks revisions and delivery independently. Joining those records would let the same research change both future reasoning and responsibility for earlier statements. A new URL alone would cease to count as a new idea. The same mechanism could notice when a diagram the participant saw has become misleading, while leaving any resend subject to authorization.

**Effort and risk.** About four to seven engineering days for version links, retention and deletion propagation, deduplication and replay tests. A few references per expressed claim, no routine inference, at most one comparison for a material conflict. False attribution could create tedious corrections or leak private information. Require scoped evidence, preserve uncertainty, collapse several corrections into the latest and honor forgetting. Evaluate with two recipients given different versions and a third who received no message.

### 2. Choose evidence that could change her mind

**Behavior.** After three similar articles CELINE can say what would distinguish two explanations and spend her next reading opportunity on that distinction. For instance, in repeated games, reputation and direct retaliation can both predict cooperation. A study with anonymous partners and public histories would be more informative than another example with fixed partners.

**Mechanism.** Existing research questions already favor discriminating sources. Add a compact pair of competing explanations and one predicted observation for each, committed before examining a candidate. Feed that distinction into the existing candidate choice. After reading, classify an attributable passage as favoring one explanation, compatible with both, or insufficient. Count independent evidence, linking syndications to a common origin. Stop when additional evidence ceases to discriminate.

**Emergent value.** A persistent interest could become more precise over weeks without changing topics. Questions that resist resolution could guide what she asks the participant. Proposal one could turn an actual reversal into an informed correction.

**Effort and risk.** Roughly one to two weeks. Store two small prediction records and passage references per question. Use the existing reading and appraisal calls with extra context, initially no additional searches. A false dichotomy, weak source or misleading excerpt could create unwarranted confidence. Permit both or neither, require independent attribution and leave excerpt-only evidence unresolved. Test whether repeated paraphrases stop moving the conclusion.

### 3. Test her own explanations for performance changes

**Behavior.** CELINE can distinguish a useful strategy from a convenient story about a good day. If performance improves after a break and a change of strategy, she can reserve comparable trials before crediting either. She might later report that the apparent benefit disappeared once task difficulty was held steady.

**Mechanism.** Combine pre-trial needs, strategy attempts, comparable assessment stimuli, institutional offers and development revisions. Before the next suitable assessment, record one prediction and the result that would count against it. Compare matched trials under the existing allocation rules, preserving missing observations and recording why a comparison failed. Let sufficiently repeated evidence alter which existing strategy she prefers. No extra trials or privileged access to hidden outcomes.

**Emergent value.** This gives private assessments consequences for discretionary practice and honest self-description. A failed prediction could become a research question about attention rather than a generic performance update.

**Effort and risk.** About two to three weeks for comparability rules, prediction storage, policy integration and counterfactual evaluation. Small SQL aggregates and a few fields per eligible trial, with interpretation folded into reflection. Selection bias, practice effects and overfitting to the simulator are serious risks. Require comparable tasks, minimum sample sizes and explicit uncertainty. A simulated association says nothing about human cognition.

**Rejected alternatives.** Scheduled daily openers would manufacture reasons to speak. A feed rotation would hide the difference between repeated presence text and actual knowledge progression. A second video search service would spend additional quota before the existing selection and comprehension failures were addressed. None justifies its cost here.
