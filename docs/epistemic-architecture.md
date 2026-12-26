# Epistemic architecture and verification

The upgrade gives CELINE a durable record of which claims she reconsidered, which evidence affected her confidence, and which questions still need work. The existing journal, PostgreSQL transactions and dispatcher own execution and recovery. Migration 016 adds structured records without recalculating legacy confidence or attributing historical evidence retroactively.

## Repository audit

Base revision `4285b3e`. This audit followed the production entry points before comparing them with the README.

| Runtime path | Verified before the change | Current behavior |
| --- | --- | --- |
| `Experience.choice → read → comprehension_step → reflection.apply` | Sources had explicit coverage and a resumable reading job. Chunk reduction produced a single note. The note could prompt a belief adjustment without a verifiable quotation. | Ordinary reading uses its existing format. Long sources add structured extraction, and active investigations or a known conflict can trigger critical examination. Selected passages must match actual source text. |
| `knowledge.link → confidence_evidence → memory → mental_state` | Deduplication already limited unknown lineage to one adjustment per proposition and direction. An unverified retelling could still move confidence once. A few event-name prefixes also supplied full weight by convention. | Scope and exact claim identity anchor a proposition. Unsupported interpretations still have links. Checked evidence can change ordinal confidence, and the revision event enters working recall. |
| `memory.context → cognitive_recall → retrieve` | Lookup already combined lexical terms, concept tags, optional embeddings, importance, recency and confidence. It excluded reviewed and superseded memories. The shortlist could be dominated by more recent or confident records. | Review queries can recover old and superseded records without a confidence bonus. Supporting and conflicting links travel with the retrieved record. A few explicit mechanism cues add a separate bounded path for tentative analogies. |
| `reflection.step → reflection_segment → apply` | Scope isolation, pagination and checkpoints already existed. Retention happened after recursive compression, which could omit a meaningful detail from the final prompt even when the original record survived. | Each batch of original records yields up to three quoted candidates. Candidate writes and cursor advancement share a transaction. Existing checkpoints can finish under their original sequence. |
| `Experience.choice → read → goals.progress` | Questions already accumulated evidence and could exhaust and reopen. One model-selected exact quote could complete a research objective. | Novel passages are candidate answers or conflicts. Repetition and ungrounded results have explicit outcomes. Consecutive unproductive attempts can defer an unresolved question without incrementing progress. |
| `reflection.step → hypotheses → research_question` | Dream hypotheses already carried source links. Each retained association could open a question automatically. | Generated material remains derived. A concrete test and a failure boundary are required before the association becomes an investigation. |
| `Workers.dispatch → outbox → intention` | A receipt established what reached a participant. Belief revision did not refer back to delivered claims. | An exact claim within a delivered practical discovery can create a scoped exposure. Material opposed evidence can form a correction intention and use ordinary eligibility, cooldown and receipt handling. |
| `Engine.select → discretionary → advance_needs` | Commitments and required activities already took priority. The optional comparative policy ranked feasible activities by immediate utility. | Recovery can get a midpoint when projected needs make an active investigation worth reconsidering in the remaining feasible window. The scheduler checks actual conditions again before selecting the next activity. |

The README's earlier scenes described outcomes that the runtime could illustrate more reliably than it could guarantee. The reading and revision path is exercised with fixtures. General conversational self-correction, reliable discovery across arbitrary domains and long-run improvements in reasoning remain empirical questions.

## Architecture decisions

**Use the existing storage and worker boundaries.** The LLM proposes claims, relations and quality assessments. PostgreSQL controls identity, scope, transaction ordering, provenance and retries. A second evaluator or autonomous supervisor would add latency and another source of judgments without establishing independence. Reading and reflection keep their existing call budgets.

**Canonicalize conservatively.** Proposition identity uses exact claim text after whitespace normalization, the claim kind and participant/channel scope. A claim limited to trained tasks stays separate from a claim about general intelligence. Different wordings can remain separate, even when they paraphrase the same idea. Embedding-based merging would increase recall of paraphrases at the risk of combining different populations, outcomes or modalities.

**Use ordinal evidence weights.** The existing numeric memory confidence remains an initial value. Each evidence direction pools unverified reports at the strongest eligible weight. A cited work contributes at most once per direction. Work identifiers help connect retellings, and the software does not infer independence from distinct DOIs or publishers. Independently identified observations can contribute separately when supplied by deterministic application code. Current web, RSS and YouTube ingestion does not have that authority. The change is `0.08 × (support − opposition)`, with the signed difference clipped to five steps and the resulting score clipped to `[0,1]`. The state records conflict when weight exists on both sides. Report extraction, quality judgment and belief status carry different fields.

**Preserve origin and retention semantics.** Each retained candidate can point to its batch record and excerpt. Source memories link to examined items. Derived records can link backward to parent memories in the same scope or a shared scope. Backward IDs prevent cycles in these parent links. Re-encountering a generated summary does not refresh its confirmation timestamp. The reviewer can still revisit dormant records, so ordinary retrieval stays small while research can recover historical material. Older rows retain their exact prior content and timestamps, including any revision previously recorded under the legacy heuristic.

**Keep consequential correction narrow.** Exact matching against successful practical-discovery delivery avoids treating quoted background context as something said. A correction requires a checked opposing passage, substantive assessed strength, and a confidence drop of roughly 0.12 or more. The outbox binds it to the initial recipient, deduplicates per exposure, and rechecks the current proposition and ordinary outreach rules. Paraphrased statements and most conversation replies fall outside the capture path. Keeping exposure history increases storage and makes erasure relevant. Exposure records follow outbox life, and scoped propositions are deleted on participant erasure.

**Treat transfer and planning as bounded aids.** A mechanism mapping stores its roles, conditions, where it can fail and a testable consequence. Only validated source excerpts can supply these records, and retrieval offers them as tentative analogies. The current vocabulary is small and misses mechanisms without explicit cues. Recovery plans use the existing needs model, one midpoint and the scheduler's reservation boundary. They make no extra inference calls. If conditions shift before the midpoint, the next decision uses current state.

## Evaluation

The baseline ran on disposable PostgreSQL 17.12 with pinned requirements and the repository's fixture models and transports. `python -m unittest discover` reported 159 cases with five skips. The focused tests use the same type of database and replace natural-language judgments with known inputs so the application can be graded against explicit ground truth. No production credentials, databases or Discord transport were used.

| Scenario | Evidence and result |
| --- | --- |
| A · Learning and correction | A practical discovery was delivered through the fixture transport. A later checked contradictory passage triggered a scoped correction, which deferred for cooldown and was then delivered to the original recipient. The test verifies the actual output and intention status. |
| B · Cross-domain recovery | The same synthetic data had zero lexical or concept match for the query about a backup data center. The mechanism route supplied a source from ecology with a common-failure boundary. This checks the retrieval contribution. It does not measure a live model's downstream inference. |
| C · Busy day | Significant records at positions 1, 20 and 38 among 40 fixture messages survived with source pointers while the model supplied empty episode summaries. The older flow selected from the summary; an equivalent empty summary could supply none of those details. |
| D · Stagnation | A novel quote produced one progress increment. Its textual duplicate and a no-passage attempt caused the question to exhaust with action `DEFER`. The quote never marked the investigation resolved. |
| E · Evidence contamination | The baseline retelling fixture moved confidence from 0.600 to 0.625. The same retellings now leave it at 0.600. Five same-study reports supply one bounded contribution. A generated dream supplies zero even when passed an observation label by the test. |
| F · Dormant knowledge | An expired memory is absent from the ordinary shortlist. The review route recovers it with the later confidence and an explicit contradiction. Delayed improvements in live answers are unevaluated. |
| G · Dream-to-research | A fixture association with a test and failure boundary produces a research question, retains both parent memory links and creates zero empirical assessments. The normal reading route separately tests candidate answers and research stagnation. A live dream-to-adjudication run remains outstanding. |
| H · Temporal coherence | With a one-hour conflict between recovery and investigation, the fixture selects 30 minutes of recovery, then the projected state favors investigation. A reservation 20 minutes away closes the available window and no midpoint is scheduled. The tests do not measure real completion time or switching frequency. |
| I · Interruption | The PostgreSQL fixture rolls back a revision and all dependent writes, reconnects, retries and observes one committed change. Existing tests cover worker restarts and a 30-day compressed world. Crash injection during each new write path remains outstanding. |

Published test entry points are `tests.test_epistemics`, the cognitive pipeline and the repository restart fixture. Compare with the same pinned requirements and a disposable database. The baseline and revised dependent-evidence assertions remain inspectable in Git. Full-suite times are test-run durations across many database schemas. They are unsuitable as a query-latency or token-cost comparison.

The new comprehension branch makes no extra inference call per chunk, and the selection-first reflection path skips recursive synthesis for new jobs. Critical extraction sends more source context where warranted. Query latency at large scale, provider token consumption, longitudinal recall, calibration against known truth and repeated trials with real models are unevaluated. The observatory exposes checked excerpts, ordinal judgments, progress and revisions for later inspection.

## Failure-mode register

| ID | Severity | Cause and mitigation | Verification or residual risk |
| --- | --- | --- | --- |
| E1 | P0 | Retellings and summaries could move confidence. Unverified material has zero weight without an assessment, and unknown independence is pooled. | Contamination and rollback fixtures pass. Paraphrased dependence across distinct publications can still be misclassified semantically. |
| E2 | P0 | Independent claim strings had no scoped canonical state. Exact identity and a revision history reduce rediscovery. | Migration fixture preserves existing records and tests distinct applicability. Paraphrase identity and reversible merges remain open. |
| E3 | P0 | Summaries could omit significant source details before retention. Select from raw batches, then checkpoint. | Busy-day fixture covers early, middle and late records. Relevance still depends on semantic selection within each batch. |
| E4 | P0 | Execution counts could stand in for outcomes. Grounded acceptance fixtures, explicit attempt outcomes and operator access distinguish some outcome changes. | Independent production model evaluation and broad ablations remain open. |
| E5 | P1 | The revision path lacked delivery context. Track exact practical discovery exposures and recheck before dispatch. | Simulated correction passes; general paraphrase and ordinary advice coverage remain open. |
| E6 | P1 | A fixed-depth pipeline and ordinary recall hid limitations and older evidence. Select reading depth and include bounded review. | Late-excerpt and dormant-recall fixtures pass. Passage ranking and source interpretation need live evaluation. |
| E7 | P2 | Topic matches could be mistaken for progress, and hypotheses could become research automatically. Separate attempts and evidence, and require a test and limit before promotion. | Duplicate and dormancy fixtures pass. Automated truth adjudication, strategy-level planning and paraphrase-aware progress remain open. |
| E8 | P2 | Surface terms miss cross-domain mechanisms. A scoped mechanism index gives the model condition and failure boundary. | Controlled retrieval contributes a distinct result. Free-form structural retrieval and analogy calibration remain open. |
| E9 | P3 | One-step appraisal could consume the remainder of a useful window. A bounded recovery alternative can preserve a later decision. | A deterministic timing comparison covers one reservation case. Longer sequences and uncertain-duration optimization remain open. |

## Verification limits

| Capability | Present limit and strongest verified behavior |
| --- | --- |
| Independently adjudicate external evidence | `Experience.read` sees item metadata and accessible excerpts. A quotation check proves that the text occurred in the supplied material. It supplies no verified mapping from reports to underlying samples or replications. DOI counting inferred independence too readily, and asking the same model to rate its own certainty did not supply independent evidence. The current path pools uncertain reports. Verified external study metadata or an independent adjudicator would enable stronger revision and explicit question resolution. |
| Generalize across topics and across time | `abstraction.recall` uses explicit mechanism cues and returns prior source passages with applicability limits. A read can nominate more abstract material, but the current controlled comparison tests retrieval contribution rather than improved decisions in unseeded situations. Testing downstream use requires delayed tasks with independently authored answers, distracting analogies and conditions where memory is withheld. |
| Report model-level calibration and production costs | Fixture models make persistence and state transitions reproducible. No comparably configured live reading/wording model or evaluation corpus was available for this branch. The observed test and simulation outcomes establish runtime behavior under controlled inputs. Generalizing those results requires multiple live runs with paired inputs, model and token budgets, independent adjudication, and separate storage and latency measurements. |

These are limits of the available evidence and evaluation, and they remain open in the failure-mode register.

## Paired runtime comparison

The original revision and the published implementation each ran `python -m tests.behavioral_evaluation --days 7 --seed 17 --counterfactual` on PostgreSQL 17 with the same deterministic fixture. Each revision ran once with participant input and once without it.

| Measure | Baseline, present | Branch, present | Baseline, absent | Branch, absent |
| --- | ---: | ---: | ---: | ---: |
| Reading / discovery calls | 17 / 14 | 17 / 14 | 17 / 14 | 17 / 14 |
| Research evidence rows / threads | 4 / 1 | 4 / 1 | 4 / 1 | 4 / 1 |
| Events counted as research goal progress | 3 | 0 | 3 | 0 |
| Delivered messages | 8 | 8 | 0 | 0 |
| Budget violations | 0 | 0 | 0 | 0 |
| Unsupported source links | 0 | 0 | 0 | 0 |

Both implementations exhausted the same investigation. The branch recorded its attempts without giving them progress credit, consistent with the fixture yielding no candidate answer. A separate known-answer test supplies a novel passage and observes one progress increment while the question stays open. The paired run supports the change in bookkeeping and gives a same-fixture call-count comparison. It cannot establish live model accuracy or production resource use.

## Release verification

The branch's full PostgreSQL suite reported 169 tests, with 164 passing and five environment-dependent skips. The final reading change narrowed when reconsideration runs and checked research quotations against the additional verified excerpts. A 24-test targeted run covered the published runtime after that change. Separate application processes passed the existing prepare/recover fixture, recovering the conversation, voice memory, reading checkpoint, reservation and reflection. Static checks covered the Python sources, the observatory JavaScript and the patch.
