# CELINE inference and resource model

**Scope:** analytical workload and cost planning. Baseline commit for the recorded measurements: `797b57d606eeba74858b7c56e0541a40b025b080`. The equations and shipped settings can guide planning, but fixture results and illustrative tariffs are historical, not a current benchmark or provider price quote. Use [configuration](../config/README.md) for exact current defaults and [inference](inference.md) for enforceable route limits.

## Inference inventory

```mermaid
flowchart TD
    A["Heartbeat and authorized input"] --> B["Deterministic schedules, leases, evidence and commitments"]
    B --> C["Seeded choices, needs and eligibility"]
    C --> D["Task-specific model proposals"]
    D --> E["Validators and evidence checks"]
    E --> F["Transactional changes and delivery"]
    B --> F
```

| Task | Trigger and shape | Accounting and failure behavior |
|---|---|---|
| wording, validation, interpretation | Inbound interpretation uses structured proposals with literal evidence. Delivery drafts text and asks for a verdict. Live wording can stream. | Interaction. Workers defer under pressure and enforce outbound validation and existing bounded attempt limits. |
| visual_reply | Authorized drawing request, revision or reconstruction. Text model proposes structured drawing data separately from rendering. | Interaction and overlapping visual cap. Invalid or unavailable proposals do not become artifacts. |
| decision, experience, visual_autonomy | Eligible candidates or experience require closed-schema appraisal, selection or drawing. | Autonomy, also the overlapping visual cap for drawing. Deterministic opportunities and scheduling still run. |
| discovery, reading | Eligible web, video and RSS work selects, extracts and interprets evidence. Long media may be split into several chunks. | Background. Evidence and job checkpoints constrain reuse and retry. Plain feed polling itself is HTTP, not model inference. |
| shared_reading | Authorized participant links can produce comprehension calls. | Optional. Unsupported or unconfirmed evidence remains unavailable. |
| reflection | Sleep schedules prior-day consolidation; extraction, synthesis and associations operate on checkpointed work. | Reflection. Retention, evidence and existing persisted checkpoints govern application. |
| embedding | Optional memory query and fact vectors. | Optional. Lexical retrieval works when vectors are unavailable. |
| vision | Authorized images, plus two-color probe (success TTL 60 min, failure TTL 5 min). | Optional. No fabricated observations. Rendering is a distinct service. |
| audio | Optional WAV endpoint on Language. Live Discord CUDA ASR and TTS use local Speech instead. | Optional if HTTP path is called. Local voice GPU is outside the API budget. |
| discovery of model IDs | Implicit local selection or explicit diagnostic. | Baseline did not meter. Cloud calls use explicit model IDs and have no billable startup probes. |

Prompt packing lives in [Language](../celine/language.py), image limits in [Vision](../celine/vision.py), and world context, checkpoints, retries and delivery in [Workers](../celine/workers.py), [Experience](../celine/experience.py) and [Reflection](../celine/reflection.py). Validators handle application schemas even when the provider offers JSON formatting. Model-independent work includes position in the schedule, calendar feasibility, authorization, cooldowns, outbox uniqueness, lexical search, and database recovery.

## Demand, scheduling and cost

For eligible triggers A_i, acceptance probability p_i and attempts K_i + R_i per operation, expected offered attempts are A_i p_i E[K_i + R_i] when the factors are homogeneous. For a single budget B_i, admitted demand is E[min(X_i,B_i)], not min(E[X_i],B_i). Correlated stages must be simulated in order: missing selection can suppress appraisal or wording downstream, and a failed validation can trigger more wording. For shared categories, truncate their combined attempt sequence; apply the drawing cap on the same attempt, never sum that cap twice. Deferred jobs can shift demand to a later day.

The shipped sum is 1,532 generation/optional attempts per local calendar day (45,960 over 30 days). This is capacity, not a forecast. Nominal heartbeat frequency is 1,440/day. The 20-second projection throttle permits at most 4,320 qualifying updates per day at that interval; the application checks every two seconds and the bridge only sends qualifying changes. A review is eligible after a cooldown and active goal checks; 96/day is the per-goal 15-minute nominal opportunity count. RSS creates up to six bucket jobs **per configured feed per 24 hours** at the default cadence (18 for the three feeds), using epoch buckets and deduplication. Fetch/cache failures and eligibility determine actual traffic. For scheduler intervals halved in isolation, the nominal opportunity count doubles. PostgreSQL heartbeat work grows with heartbeat frequency, and provider calls grow only when additional ticks change eligibility or fill unused work capacity.

For independently served classes with mean service time E[S] seconds and event rate λ/second, offered concurrency is ΣλE[S]. Effective capacity c must exceed this sum for a stable stationary queue. Two class arrivals/second at 1 second mean already saturate two slots. A burst of five three-step turns spread over 30 seconds requires 0.5 attempts/sec, or 1.5 occupied slots at 3 seconds per attempt. At 12 seconds per attempt the same burst needs six slots. Rate limits and the sequential work inside each PostgreSQL-backed worker can lower effective capacity further. Measure foreground queue latency separately from API latency and monitor oldest due work. Fixture duration is not provider service time.

For standard token rates in USD/MTok, cost is Σ(Tin × Pin + Tout × Pout)/1e6. Separate cache writes and reads where billed differently. Anthropic ordinary input excludes cache tokens. OpenAI-style reasoning is already part of completion totals when present as a breakdown. Gemini reports thought tokens separately from candidates. Add provider-specific audio durations or media charges where applicable. The runtime estimates at operator-configured upper-envelope rates, reserves before dispatch, and leaves ambiguous outcomes charged against the reservation. Taxes, account-wide use, stale prices and provider-side billing adjustments are outside the ledger.

## Context and behavior

Character limits count the serialized application context only. Provider framing, policy instructions, identity, image units, caching, and the completion reservation are additional. Enforce `input bound + reserved output <= context capacity` before cloud dispatch. For text the defensive estimate uses UTF-8 byte length and framing allowance, which is deliberately larger than typical tokenizer counts. A single 30,000-character packed context plus a 4,096-token completion can exceed a 32,768-token route under this policy even before instructions. The drawing packer allows 96,000 characters and up to 8,192 output tokens; multilingual UTF-8 can require much more room. The bound is a conservative model assumption, not an exact tokenizer guarantee. Failure leaves the existing context intact.

At 08:30 the first weighted draw, absent a previous eligible choice, has probabilities 1/2 read, 1/3 review and 1/6 exercise. Subsequent draws exclude the preceding eligible activity and slots last a seeded 35–75 minutes until the window boundary. Engine protections, appointments, needs and discretionary comparisons change realized time shares. Check-ins compare one seeded participant-day draw with score × chance after a score threshold, preference, cooldown and reciprocity checks. At the default threshold of 0.45 and chance 0.85 the conditional test at the threshold is 38.25%. Repeated opportunities on the same day share a draw.

Interest update is an EMA with α = 0.08 and a half-life of 8.31 successful updates for that topic. α = 0.04 gives 16.98 updates and α = 0.16 gives 3.98. Zero freezes the weight and one replaces it. Retention ranks textual and historical features using configured weights, then thresholds the combined score. Raising the threshold rejects marginal evidence; changing one normalized weight shifts the influence of other terms. Retrieval count is distinct from whether a memory is retained. See [knowledge](../celine/knowledge.py), [experience](../celine/experience.py) and [check-ins](../celine/checkins.py).

Configurations are compared by completed eligible opportunities, foreground delay, failed/denied attempts, evidence-backed memory and reflection completion, and unwanted outreach. Compare cost and latency jointly; settings with equal fixture outcomes and higher cost are dominated only for that fixture. Synthetic fixtures cannot measure real-model grounding, preferred personality or real user satisfaction. Preserve the shipped baseline until a behavioral change is supported by evidence.


## Reproduction and observed fixtures

Run the repository's PostgreSQL tests with `CELINE_TEST_URL` pointing to a disposable database named `celine_test`. The long-duration workload checks use fixed seeds 17 and 83, five simulated scheduler samples a day, timestamped evidence, and staged process-object replacement after days 8 and 19 in the 30-day runs.

```sh
python -m tests.behavioral_evaluation --counterfactual --days 1 --tokenizer o200k_base
python -m tests.behavioral_evaluation --counterfactual --days 7 --tokenizer o200k_base
python -m tests.behavioral_evaluation --counterfactual --days 30 --tokenizer o200k_base
python tools/resource_model.py
```

The optional tokenizer flag requires `tiktoken`, used only for analysis. The fixture counts tokens across actual sent message content, including identity, instructions and packed state. Observed OpenAI-tokenizer counts omit provider framing and generated output. Byte-bound counts include CELINE's framing allowance but omit completion reservation. The dialogue request sample does not measure vision or drawing prompts and is not a production model performance test.

| Days | Seed | Dialogue requests | Text p50 / p95 / p99 / max | Admission input p50 / p95 / p99 / max |
| ---: | ---: | ---: | --- | --- |
| 1 | 17 | 3 | 2,842 / 3,252 / 3,252 / 3,252 | 12,975 / 14,102 / 14,102 / 14,102 |
| 1 | 83 | 3 | 3,158 / 3,403 / 3,403 / 3,403 | 14,044 / 14,790 / 14,790 / 14,790 |
| 7 | 17 | 21 | 3,708 / 4,865 / 5,099 / 5,099 | 15,497 / 19,251 / 20,337 / 20,337 |
| 7 | 83 | 20 | 3,817 / 5,034 / 5,159 / 5,159 | 15,682 / 19,360 / 20,033 / 20,033 |
| 30 | 17 | 47 | 3,942 / 5,306 / 5,354 / 5,354 | 16,231 / 20,038 / 21,207 / 21,207 |
| 30 | 83 | 37 | 4,129 / 5,379 / 5,452 / 5,452 | 16,912 / 20,389 / 20,605 / 20,605 |


The largest tested ordinary request reserved 21,207 input units and 4,096 completion tokens, so the measured minimum combined allowance is 25,303. A 32,768 window fits this sample. With 96,000 packed ASCII characters a detailed drawing can exceed 104,192 units before identity and framing, and three-byte UTF-8 text can make the same 96,000-character allowance exceed 296,192. Select a larger route or accept explicit context refusal for those cases.

| Simulated days | Absent calls per seed | Present calls (17 / 83) | Causal assessment episodes per seed | Duplicate deliveries |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 5 / 5 | 8 / 8 | 1 | 0 |
| 7 | 34 / 34 | 57 / 56 | 7 | 0 |
| 30 | 43 / 43 | 92 / 83 | 30 | 0 |

The unchanged branch produced 43 absent calls per seed and 90/83 present calls across the 30-day workload. The release matched private reading (nine per seed), causal assessment episodes (30), research threads (two/three), zero unsupported links, and zero duplicate deliveries. Seed 17 showed one extra evidence-linked discovery delivery and two additional wording/validation attempts in this run. The run had no budget violations. A localhost fixture's observed round trips include shared runner load and cannot establish live provider latency. The month-long restart test separately exercises repeated reflection checkpoints.

## Planning assumptions and USD forecasts

The projection uses 1,440 seeded sample days per workload across four seeds. Busy days vary eligible opportunities together by ±30%. A turn typically uses interpretation, wording and validation. Independently controlled retries and extra stages can add attempts. Distinct attempt classes use expected input/output tokens of 4,100/180 (interaction), 3,200/250 (optional), 4,000/350 (background), 5,800/500 (reflection) and 3,500/330 (autonomous). Draw attempts add 13,000/1,600 to their ordinary interaction assumptions. Only the dialogue input scale is anchored to the fixture tokenization above. Output, extended prompts and image equivalents are planning assumptions. Run additional profiles with your own measured values.

Prices retrieved December 17, 2026, in USD per million standard uncached text tokens. No promotional or free allowance assumed.

| Provider | Example model | Input | Output | Official pricing |
| --- | --- | ---: | ---: | --- |
| Gemini | `gemini-3.1-flash-lite` | $0.25 | $1.50 | [Gemini developer API](https://ai.google.dev/gemini-api/docs/pricing) |
| OpenAI | `gpt-5.4-mini` | $0.75 | $4.50 | [Model pricing](https://developers.openai.com/api/docs/models/gpt-5.4-mini) |
| Anthropic | `claude-haiku-4-5-20251001` (legacy reference) | $1.00 | $5.00 | [Model pricing](https://platform.claude.com/docs/en/models/haiku-4-5/overview) |
| OpenRouter | `openai/gpt-5.4-mini` | $0.75 | $4.50 | [Model page](https://openrouter.ai/openai/gpt-5.4-mini) |

At different effective tariffs for caching or routing, substitute the actual prices. For a custom endpoint use its provider's rates. Local has zero model API charge when self-hosted, with hardware costs estimated as kW × operating hours × energy price. For a separate duration-priced transcription, add billable minutes × USD/minute. Local CUDA voice consumes local compute; provider search and hosted transcription fees are not included in the example estimates.

| Scenario | Mean attempts/day | Monthly input / output | Gemini | OpenAI | Anthropic | OpenRouter |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Participant absent | 7.08 | 0.92M / 0.08M | $0.35 | $1.06 | $1.33 | $1.06 |
| Light (4 turns/day) | 23.97 | 2.96M / 0.19M | $1.03 | $3.08 | $3.91 | $3.08 |
| Moderate (14 turns/day) | 67.65 | 8.17M / 0.47M | $2.75 | $8.26 | $10.53 | $8.26 |
| Heavy (60 turns/day) | 249.33 | 29.79M / 1.56M | $9.79 | $29.37 | $37.60 | $29.37 |
| Research-intensive | 74.98 | 9.11M / 0.68M | $3.30 | $9.89 | $12.51 | $9.89 |
| Voice and visual intensive | 129.07 | 19.46M / 1.43M | $7.01 | $21.04 | $26.62 | $21.04 |
| Autonomy-intensive | 64.51 | 7.84M / 0.56M | $2.79 | $8.38 | $10.62 | $8.38 |
| Every shipped call slot filled | 1532.00 | 191.04M / 10.31M | $63.23 | $189.69 | $242.60 | $189.69 |


The absence projection represents a connected, eligible installation and allows more reading and consolidation than the fixed fixture. The maximum-permitted row uses the shipped attempt caps and the workload token averages, not every request's worst-case size. Only the configured local call caps and the runtime admission bound constrain worst-case reservations. Doubling billable token volumes or tariffs doubles these first-order costs. Under that sensitivity the moderate OpenAI example goes from $8.26 to $16.52 and the heavy example goes from $29.37 to $58.74. A $5 target can fit the example light usage, but the $5 threshold cannot sustain a $8.26 moderate workload at that same tariff without a cheaper route or fewer calls/less context. At $15 the research example fits at the printed reference rates. The $30 heavy example leaves less than a dollar of OpenAI price or usage headroom. $100 accommodates the illustrated heavy sensitivity, while it falls below the illustrative shipped saturation cost for OpenAI and Anthropic.

Derive the attempt caps as ceil(workload empirical p99 × headroom multiplier). [The reproducible model](../tools/resource_model.py) records the headroom choices. Research and consolidation receive extra headroom for retries and backlog, interaction-intensive limits reserve capacity for a busier day, and cloud economy preserves at least one planned RSS session while constraining external acquisition. The goal-cap increases and multimodal render allowances are explicit product choices: seven active goals and three starts for a broader agenda, and up to 20 drawing attempts and 24 renders for six modeled daily drawing opportunities. Preserve identity, world timing, retention and validators in each profile. Forecasts show near-identical modeled success under the high shipped ceilings and the tighter presets because the fixture demand lies below the thresholds; the tighter ceilings bound runaway workload. There is no evidence here of changed model output quality.

No shipped cognition or world value changed. The Compose template keeps local model selection and timeout behavior by default.
