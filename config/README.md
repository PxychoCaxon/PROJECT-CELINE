# Configuring CELINE

**Scope:** authoritative reference for shipped JSON settings and preset overrides. For deployment and restart commands, see [operations](../OPERATIONS.md); for model credentials, provider-specific routes and USD caps, see [inference](../docs/inference.md). Profile costs are illustrative workload estimates, not billing guarantees. The seven presets override selected JSON values; they do not configure provider credentials or change database deployment.

Edit [cognition.json](cognition.json) and [world.json](world.json) or apply a profile below. All settings are loaded at process start. Recreate the gateway with `docker compose up -d --force-recreate celine-discord-gateway` after changing mounted JSON or gateway environment values. Preserve any configured Compose overrides. If changing renderer enablement, run `docker compose up -d` so the renderer is also recreated as necessary. The scheduler, database state and source history use the same deployment. Back up the original JSON before replacing it and preserve the existing database volumes.

The tables show the shipped JSON values, type and unit, bounds and tuning behavior. Keep each shipped value unless the profile table explicitly overrides it or your requirements call for a change. Numbers called out as enforced by the loader can be checked in [World](../celine/world.py). Visual numeric bounds apply when drawings are enabled. For looser inputs, the table gives operational recommendations and known dependencies instead of asserting that every possible input is tested. Start with one profile, keep a stable seed for comparisons, and check the Observatory for missed work, denied requests and time-to-reply.

A routine entry such as `["08:30", {"read":3,"review":2,"exercise":1}]` gives first-draw probabilities of 50%, 33⅓% and 16⅔% when none is excluded. Subsequent slots exclude the last eligible choice. To change the afternoon mix, edit the 13:00 weights and keep the sleep and session windows. Bookings, required work and ordinary availabilities are still evaluated by the engine. See the [resource model](../docs/resource-model.md) for how intervals, budgets and probabilities interact.


## Conversation, assessments and memory

| Setting | Shipped JSON | Type, range and unit | How to tune it | Implementation |
| --- | --- | --- | --- | --- |
| `causal_assessments` | `true` | boolean | Enables action-dependent institutional assessments and their outcome records. false removes causal trials and their follow-ups. Keep true for all profiles. | [world_experience.py](../celine/world_experience.py) |
| `compare_discretionary` | `true` | boolean | Enables explicit deterministic comparison of eligible discretionary activities. false uses the alternate simpler selection policy. Keep true for reproducible behavioral comparisons. | [autonomy.py](../celine/autonomy.py) |
| `institution_daily_capacity` | `2` | integer 0–2, allocation units per local day | More capacity lets institutional decisions fund more follow-up trials. Zero blocks new allocations while ordinary assessments can continue. Extra trials may produce more experiences to interpret. | [institution.py](../celine/institution.py) |
| `debounce_seconds` | `1.2` | nonnegative number, seconds | Batches nearby inbound messages. Higher values can reduce calls per burst but delay the first interpretation. Zero removes this base debounce, subject to other queue conditions. | [workers.py](../celine/workers.py) |
| `max_latency_hours` | `24` | positive integer, hours | Bounds useful lifetime of pending messages and applicable outbound work. Larger values keep work eligible longer through outages. Smaller values expire stale work sooner. | [workers.py](../celine/workers.py) |
| `idle_minutes` | `15` | nonnegative integer, minutes ≤ away_minutes | Elapsed silence after which a thread becomes idle. Raise it to maintain a current topic longer. Zero allows immediate idle classification when eligible. | [temporal.py](../celine/temporal.py) |
| `away_minutes` | `90` | nonnegative integer, minutes ≥ idle_minutes | Elapsed silence for away classification and resumption handling. Raise for slower thread separation. Zero with idle_minutes zero makes silence age gates immediate. | [temporal.py](../celine/temporal.py) |
| `thread_days` | `7` | positive integer, days | How long conversation threads stay eligible before closure. Longer horizons retain more continuity and can extend context. Smaller values close stale threads earlier. | [temporal.py](../celine/temporal.py) |
| `summary_turns` | `12` | positive integer, turns | Queues conversation summarization at turn multiples when eligible. Larger values reduce summary opportunities. One considers every eligible turn and can load optional cognition. | [temporal.py](../celine/temporal.py) |
| `retention` | `true` | boolean | Enables writing and consolidating eligible memories. false suppresses retention and sleep-triggered reflection without purging PostgreSQL history. Keep true across profiles. | [workers.py](../celine/workers.py) |
| `working_days` | `7` | positive integer, days | Lifetime for working evidence and selected goals, and age after which processed attachment observations are cleared. Raise for longer follow-up windows. Lower to reduce stale working material. | [app.py](../celine/app.py), [experience.py](../celine/experience.py), [goals.py](../celine/goals.py) |
| `retention_threshold` | `0.28` | number 0–1, score | Floor used during reflection selection. Raising it reduces marginal candidates. lowering it may retain more noisy material. Zero removes the score floor but still requires evidence and validation. | [reflection.py](../celine/reflection.py) |
| `importance_weights` | `{"usefulness": 0.25,"personal": 0.2,"novelty": 0.2,"significance": 0.15,"recurrence": 0.1,"continuity": 0.1}` | object, nonnegative weights with positive total | Six exact keys. Values are normalized by their sum, so increasing a weight increases relative influence. Keep defaults unless testing retention on a fixed corpus. | [knowledge.py](../celine/knowledge.py) |
| `importance_weights.usefulness` | `0.25` | number 0–1, weight | Higher values favor items with more meaningful terms. Zero removes the direct usefulness term. | [knowledge.py](../celine/knowledge.py) |
| `importance_weights.personal` | `0.2` | number 0–1, weight | Higher values favor markers of participant interests, preferences and related personal content. Zero removes that feature. | [knowledge.py](../celine/knowledge.py) |
| `importance_weights.novelty` | `0.2` | number 0–1, weight | Higher values favor low overlap with existing facts. Zero removes the novelty feature. | [knowledge.py](../celine/knowledge.py) |
| `importance_weights.significance` | `0.15` | number 0–1, weight | Higher values favor material containing outcome, contradiction or significance markers. Zero removes that feature. | [knowledge.py](../celine/knowledge.py) |
| `importance_weights.recurrence` | `0.1` | number 0–1, weight | Higher values favor related recurring subject matter. Zero removes that feature. | [knowledge.py](../celine/knowledge.py) |
| `importance_weights.continuity` | `0.1` | number 0–1, weight | Higher values favor continuity signals such as linked evidence. Zero removes that feature. | [knowledge.py](../celine/knowledge.py) |

## Drawing, images and response limits

| Setting | Shipped JSON | Type, range and unit | How to tune it | Implementation |
| --- | --- | --- | --- | --- |
| `visual_enabled` | `false` | boolean, overridden by CELINE_VISUAL_ENABLED | Master artifact workflow switch. false disables generation and rendering. true requires the renderer and activates visual bounds. Separate vision inspection can work without drawings. | [visual_store.py](../celine/visual_store.py) |
| `visual_requested` | `true` | boolean | Allows participant-requested drawing planning when visual_enabled is true. false skips this route and avoids associated generation/render work. | [workers.py](../celine/workers.py) |
| `visual_autonomous` | `true` | boolean | Allows eligible self-initiated drawings when visual_enabled is true. false reserves artifacts for requests or other explicitly supported paths. | [autonomy.py](../celine/autonomy.py) |
| `visual_creative` | `true` | boolean | Enables free-form composition when visual_enabled is true. false limits creation to supported non-creative routes such as diagram operations. | [visual.py](../celine/visual.py) |
| `visual_ingest` | `false` | boolean | Allows editable diagram ingest when visual_enabled is true. true permits bounded uploaded scene processing. false rejects editable ingest. | [bridge.py](../celine/bridge.py), [visual.py](../celine/visual.py) |
| `visual_sharing` | `true` | boolean | Allows eligible completed visual artifacts to be queued for contact. false keeps autonomous artifacts private and blocks automatic sharing. | [visual_store.py](../celine/visual_store.py), [workers.py](../celine/workers.py) |
| `visual_daily_renders` | `16` | integer 1–100, render jobs per day | Higher values allow more rendering and storage. Lower values defer or refuse eligible render attempts earlier. Bounded when visual_enabled. | [visual_store.py](../celine/visual_store.py) |
| `visual_daily_model_calls` | `12` | integer 1–100, attempts per local day | Shared visual_reply and visual_autonomy cap. Each attempt also consumes its primary bucket. Raise only if cost and renderer capacity allow. Bounded when visual_enabled. | [language.py](../celine/language.py) |
| `visual_concurrency` | `1` | integer 1–2, concurrent renders | Higher permits a second render job and more peak CPU/RAM. One is suitable for a single small renderer. Bounded when visual_enabled. | [app.py](../celine/app.py), [visual_store.py](../celine/visual_store.py) |
| `visual_scene_elements` | `64` | integer 4–128, elements | Larger scenes permit more detail at higher generation, validation and render cost. Smaller scenes constrain complexity. Bounded when visual_enabled. | [visual.py](../celine/visual.py), [visual_store.py](../celine/visual_store.py) |
| `visual_brief_model_tokens` | `4096` | integer 1800–16384, output tokens | Soft upper selection for ordinary requested drawing. effective cap is min of this and visual_model_tokens. Higher allows detail and increases reserved cost. Bounded when visual_enabled. | [language.py](../celine/language.py) |
| `visual_model_tokens` | `8192` | integer 1800–16384, output tokens | Caps detailed and autonomous scene completion. Higher costs more to reserve and needs more context. too low can truncate JSON. Bounded when visual_enabled. | [language.py](../celine/language.py) |
| `model_completion_tokens` | `4096` | integer 768–16384, output tokens | General completion ceiling including most validators and vision requests. Increases raise reservation and context demand. KoboldCpp plain verdict has its own ceiling of eight. Zero rejected. | [language.py](../celine/language.py) |
| `visual_artifact_bytes` | `8388608` | integer 65536–33554432, bytes | Caps stored scene/specification-related payload size. Higher supports more elaborate artifacts and raises storage pressure. Bounded when visual_enabled. | [visual_store.py](../celine/visual_store.py) |
| `visual_preview_bytes` | `2097152` | integer 65536–4194304, bytes | Caps renderer preview PNG size. Higher retains larger previews. Lower can reject otherwise valid renders. Bounded when visual_enabled. | [visual_store.py](../celine/visual_store.py) |
| `visual_attachment_bytes` | `4194304` | integer 65536–8388608, bytes | Caps outgoing drawing attachment payload. Larger values accommodate richer files within Discord limits. Bounded when visual_enabled. | [visual_store.py](../celine/visual_store.py) |
| `visual_storage_bytes` | `268435456` | integer 1048576–2147483648, bytes | Operational artifact storage ceiling. More room preserves more ready artifacts. less increases pressure on cleanup/admission. Bounded when visual_enabled. | [visual_store.py](../celine/visual_store.py) |
| `visual_timeout` | `24` | integer 22–60, seconds | Renderer request timeout. Higher tolerates slow workers but holds a render slot longer. Lower bounds waiting and can retry more often. Bounded when visual_enabled. | [visual_store.py](../celine/visual_store.py) |
| `visual_retry_limit` | `4` | integer 1–8, attempts | Higher retries recover more transient renderer failures but consume more work. One permits initial attempt only. Bounded when visual_enabled. | [visual_store.py](../celine/visual_store.py) |
| `visual_retention_days` | `90` | integer 1–3650, days | Ordinary ready-artifact retention period. Shorter reduces disk use and old attachment availability. Bounded when visual_enabled. | [visual_store.py](../celine/visual_store.py) |
| `visual_revision_days` | `45` | integer 1–3650, days | Retention age for applicable historical revisions. Shorter reduces space and version history. Bounded when visual_enabled. | [visual_store.py](../celine/visual_store.py) |
| `images_per_message` | `3` | nonnegative integer, images | Higher inspects more authorized attachments and can increase optional model calls. Zero skips image observation requests. | [experience.py](../celine/experience.py) |
| `image_bytes` | `8388608` | positive integer, bytes | Input image byte cap before normalization. Higher permits heavier downloads/decodes. Images still shrink to fit 1280 × 1280 pixels before vision. | [vision.py](../celine/vision.py) |
| `image_pixels` | `16000000` | positive integer, pixels | Declared image area cap before normalization. Higher allows more decode memory. Lower may reject high-resolution uploads that otherwise normalize safely. | [vision.py](../celine/vision.py) |

## Research and optional models

| Setting | Shipped JSON | Type, range and unit | How to tune it | Implementation |
| --- | --- | --- | --- | --- |
| `optional_models` | `true` | boolean | Allows optional provider routing, media comprehension and autonomous opportunities. false disables those gates, including separate reading/reflection routes, rather than being an economy preset. | [language.py](../celine/language.py), [autonomy.py](../celine/autonomy.py) |
| `youtube_browsing` | `true` | boolean | Enables eligible YouTube discovery with the configured key and optional_models. false suppresses autonomous YouTube sessions. API quotas and available transcript evidence still apply. | [media.py](../celine/media.py) |
| `rss_reading` | `true` | boolean | Allows feed polling and eligible autonomous reading. false stops feed opportunities. Existing memories persist. | [autonomy.py](../celine/autonomy.py) |
| `web_search` | `true` | boolean | Allows eligible hosted search with its separate key, optional_models and approved hosts. false suppresses web discovery work. | [media.py](../celine/media.py) |
| `web_sessions` | `1` | nonnegative integer, sessions per local day | Higher increases web reading opportunities under task caps. Zero stops new autonomous web reading windows. | [autonomy.py](../celine/autonomy.py) |
| `web_candidates` | `4` | integer 1–20, results per search | More candidates cost selection context and can increase eligible examination. Lower concentrates evaluation. Empty host allowlist can still prevent useful results. | [media.py](../celine/media.py) |
| `web_daily_requests` | `12` | positive integer, search calls per local day | Independent web API quota. Raising may increase service charges and available evidence. Disable web_search to stop autonomous use. | [media.py](../celine/media.py) |
| `web_article_hosts` | `["www.quantamagazine.org","arxiv.org","www.sciencedaily.com"]` | list of lowercase host strings | Allowlist for direct public HTTPS search results. Empty list makes web discovery unavailable. Add exact trusted hosts to expand evidence without adding search quotas. | [media.py](../celine/media.py) |
| `reflection` | `true` | boolean | Schedules consolidation of the preceding local day when entering sleep and retention is on. false stops new scheduled sleep reflection. | [autonomy.py](../celine/autonomy.py) |
| `dream_associations` | `true` | boolean | Enables the optional associative stage of reflection when eligible. false removes dream-association attempts while retaining consolidation. | [reflection.py](../celine/reflection.py) |
| `rss_poll_hours` | `4` | positive integer, hours | Default UTC epoch bucket length per feed. Higher reduces nominal fetch opportunities, lower increases them. A feed hours field overrides this value. | [autonomy.py](../celine/autonomy.py) |
| `rss_sessions` | `2` | nonnegative integer, sessions per local day | Higher allows more reading opportunities, bounded by available evidence, attention and inference. Zero skips autonomous reading sessions. polling can still run. | [autonomy.py](../celine/autonomy.py) |
| `rss_candidates` | `2` | positive integer, items per session | Size of the candidate set for RSS exploration. Higher can improve selection and increase evidence processing. lower favors shorter sessions. | [experience.py](../celine/experience.py) |
| `youtube_sessions` | `2` | nonnegative integer, sessions per local day | Higher increases eligible video study sessions. Zero stops autonomous video sessions but does not disable authorized shared links. | [autonomy.py](../celine/autonomy.py) |
| `youtube_candidates` | `3` | positive integer, candidates | Maximum requested candidates per YouTube search. Larger candidate sets raise selection work and must fit the service's own limits. | [media.py](../celine/media.py) |
| `youtube_daily_requests` | `60` | positive integer, API requests per local day | Quota for YouTube API attempts. Higher can increase service consumption. Zero rejected. Use the provider switch and key policy to disable discovery. | [media.py](../celine/media.py) |
| `video_min_seconds` | `15` | nonnegative integer, seconds ≤ video_max_seconds | Lower bound during discovery. Raising excludes short videos. Zero removes this minimum duration filter. | [experience.py](../celine/experience.py) |
| `video_max_seconds` | `900` | positive integer, seconds ≥ video_min_seconds | Upper bound during discovery. Raising permits longer evidence and possible chunk work. Lower avoids long study load. | [experience.py](../celine/experience.py) |
| `urls_per_message` | `3` | nonnegative integer, links | Bounds authorized link analysis per message. Higher can add comprehension requests. Zero suppresses that acquisition path. | [experience.py](../celine/experience.py) |
| `media_characters` | `48000` | positive integer, characters | Global extracted text cap per item. Raise for fuller long-form evidence with larger prompts and more chunks. Lower creates shorter evidence and can miss late detail. | [media.py](../celine/media.py) |
| `chunk_characters` | `3500` | positive integer, characters | Chunk size for long material. At fixed material size, a smaller size tends to increase chunk count, a larger size context pressure per request. | [media.py](../celine/media.py), [experience.py](../celine/experience.py) |
| `feeds` | `[{"id": "evolution","url": "https://www.sciencedaily.com/rss/plants_animals/evolution.xml","topic": "evolution and natural selection","reliability": "research news excerpt"},{"id": "games","url": "https://rss.arxiv.org/rss/cs.GT","article_hosts": ["arxiv.org"],"topic": "game theory and strategic interaction","reliability": "preprint abstract"},{"id": "planetary-science","url": "https://www.jpl.nasa.gov/feeds/news/","topic": "planetary science and instrumentation","reliability": "institutional research news"}]` | list of feed objects | Additional feeds add independent polling buckets and candidate evidence. Empty list suppresses feed polling. Keep IDs stable to preserve queued references and provenance. | [autonomy.py](../celine/autonomy.py), [experience.py](../celine/experience.py) |
| `feeds[].id` | Per entry | unique nonempty string | Stable feed label used for bucket and provenance keys. Renaming can produce new bucket identities and strand pending references. | [autonomy.py](../celine/autonomy.py), [experience.py](../celine/experience.py) |
| `feeds[].url` | Per entry | nonempty public HTTPS URL, port 443 or implicit | RSS source and implicit article hostname. A new URL changes both syllabus and trust boundary. Public fetch rules still validate destinations. | [media.py](../celine/media.py) |
| `feeds[].topic` | Per entry | nonempty string | Topic attached to captured evidence. Changing it redirects how experience and interests are indexed and discussed. | [experience.py](../celine/experience.py) |
| `feeds[].reliability` | See rule | optional string, omitted fallback unspecified | Source provenance label kept with evidence. It describes source type. changing the text cannot confer verification. | [media.py](../celine/media.py) |
| `feeds[].article_hosts` | See rule | optional list of lowercase hosts, omitted fallback empty | Additional exact hosts accepted for that feed's articles. Broader lists permit more acquisition. omit to allow only the feed host. | [media.py](../celine/media.py) |
| `feeds[].hours` | See rule | optional positive number, hours, omitted fallback rss_poll_hours | Overrides the global polling bucket for this feed. Smaller intervals increase fetch opportunities. Omit to use the global value. | [autonomy.py](../celine/autonomy.py) |

## Autonomy, outreach and daily budgets

| Setting | Shipped JSON | Type, range and unit | How to tune it | Implementation |
| --- | --- | --- | --- | --- |
| `proactive_daily` | `2` | nonnegative integer, outreach per local day | Limits applicable discretionary sends. Higher can increase participant interruptions and generation. Zero blocks those sends while ordinary replies follow separate rules. | [workers.py](../celine/workers.py) |
| `proactive_cooldown_hours` | `4` | nonnegative number, hours | Minimum time between applicable proactive actions in dispatch. Raising spaces them farther apart. Zero removes this interval while other eligibility gates still apply. | [workers.py](../celine/workers.py) |
| `proactive_threshold` | `0.6` | number 0–1, score | Minimum desirability gate for applicable discretionary sending. Higher favors stronger candidates. Lower permits more outreach subject to cooldowns and participant preferences. | [experience.py](../celine/experience.py), [workers.py](../celine/workers.py) |
| `sharing_weights` | `{"engagement": 0.3,"novelty": 0.15,"desire_to_discuss": 0.25,"participant_relevance": 0.1,"significance": 0.2,"repetition_cost": -0.2}` | object, six exact signed weights | Controls weighted utility before outreach thresholds. Five weights lie in 0–1, repetition_cost in −1–0. Change jointly with proactive_threshold and test send incidence. | [experience.py](../celine/experience.py) |
| `sharing_weights.engagement` | `0.3` | number 0–1, weight | Raise to emphasize how engaged she is with the source. Zero removes that term. | [experience.py](../celine/experience.py) |
| `sharing_weights.novelty` | `0.15` | number 0–1, weight | Raise to favor unfamiliar material. Zero removes the novelty term. | [experience.py](../celine/experience.py) |
| `sharing_weights.desire_to_discuss` | `0.25` | number 0–1, weight | Raise to favor topics she has a motive to discuss. Zero removes that term. | [experience.py](../celine/experience.py) |
| `sharing_weights.participant_relevance` | `0.1` | number 0–1, weight | Raise to favor material relevant to the participant. Zero removes that term. | [experience.py](../celine/experience.py) |
| `sharing_weights.significance` | `0.2` | number 0–1, weight | Raise to favor important or consequential material. Zero removes that term. | [experience.py](../celine/experience.py) |
| `sharing_weights.repetition_cost` | `-0.2` | number −1–0, signed weight | Move farther below zero to penalize repeats more. At zero there is no utility subtraction from this term. | [experience.py](../celine/experience.py) |
| `daily_autonomous_calls` | `32` | positive integer, attempts per local day | Caps decision, experience and autonomous visual inference together. Raise for more independent appraisal, lower to defer work. Zero rejected. | [language.py](../celine/language.py) |
| `review_interval_minutes` | `15` | positive integer, minutes | Cooldown between eligible reviews of a research goal. Smaller values reopen evaluation faster but duplicate signatures and current activity still gate calls. | [autonomy.py](../celine/autonomy.py) |
| `max_active_goals` | `5` | positive integer, goals | Controls active goal capacity. Larger values increase concurrent threads and retrieval pressure. Lower favors a smaller agenda. | [goals.py](../celine/goals.py) |
| `daily_new_goals` | `2` | positive integer, goals per local day | Controls creation throughput. Higher grows the agenda faster within active capacity. Lower reduces short-lived churn. | [goals.py](../celine/goals.py) |
| `experience_significance` | `0.35` | number 0–1, score | Threshold for treating eligible recorded experiences as significant. Raising reduces marginal interpretation and outreach triggers. Zero allows every otherwise valid score. | [experience.py](../celine/experience.py) |
| `measurement_variation` | `0.04` | number 0–1, scale | Magnitude of seeded measurement variation in world activities where it applies. Higher yields wider variation in observed metrics. Zero removes this noise term. | [world_experience.py](../celine/world_experience.py) |
| `discovery_intention_hours` | `72` | positive integer, hours | Lifetime of discovery-sharing intentions. Higher allows more scheduling chances and a larger pending backlog. Lower expires stale material sooner. | [experience.py](../celine/experience.py) |
| `social_intention_hours` | `24` | positive integer, hours | Lifetime of social intentions, including eligible check-ins. Higher tolerates temporary unavailability. Lower makes deferred outreach become stale sooner. | [checkins.py](../celine/checkins.py), [workers.py](../celine/workers.py) |
| `topic_cooldown_hours` | `48` | nonnegative integer, hours | Separates repeated treatment of the same topic where checked. Raising discourages repetition. Zero removes this timed gate. | [experience.py](../celine/experience.py) |
| `interest_alpha` | `0.08` | number 0–1, EMA coefficient | Larger values respond faster to topic-level observations. Default half-life is 8.31 updates, zero freezes and one replaces with the latest signal. | [experience.py](../celine/experience.py) |
| `research_depth` | `3` | positive integer, steps | Depth bound for linked research work. Larger allows more follow-ups and model/API work. One restricts follow-on research while retaining initial evidence. | [experience.py](../celine/experience.py) |
| `daily_background_calls` | `80` | positive integer, attempts per local day | Shared bound for discovery and reading. Increase for more evidence acquisition under budget. Reduce to defer work or constrain chunk/sessions first. Zero rejected. | [language.py](../celine/language.py) |
| `daily_reflection_calls` | `60` | positive integer, attempts per local day | Bounds consolidation, synthesis and dream-stage attempts. Lowering too far can strand checkpoints. raising permits more same-day work under the dollar cap. Zero rejected. | [language.py](../celine/language.py) |
| `daily_interaction_calls` | `1200` | positive integer, attempts per local day | Bounds interpretation, wording, validation and participant visual planning. One reply can consume several attempts. Lowering reduces burst capacity. Zero rejected. | [language.py](../celine/language.py) |
| `daily_optional_calls` | `160` | positive integer, attempts per local day | Bounds embeddings, vision and its probes, audio, shared reading and local model discovery. Smaller values push more paths to their bounded omissions or fallbacks. Zero rejected. | [language.py](../celine/language.py) |

## World identity, time and contact

| Setting | Shipped JSON | Type, range and unit | How to tune it | Implementation |
| --- | --- | --- | --- | --- |
| `zone` | `"Asia/Kolkata"` | string, IANA timezone | Controls civil schedule, local task-accounting dates and interpretation of dates. Compose CELINE_TIMEZONE overrides it. Keep the override in sync when changing. Paid budgets use UTC. | [world.py](../celine/world.py), [language.py](../celine/language.py) |
| `seed` | `"celine-world-v1"` | string, stable simulation seed | Changes future seeded choices, schedule slots and event draws. No numeric ordering. Keep the seed stable when reproducing a run. | [world.py](../celine/world.py) |
| `room` | `"white research room"` | string, display text | Room label sent as world context. Changing it changes descriptions and may slightly change prompt size. | [engine.py](../celine/engine.py) |
| `actors` | `{"the org.": "research organization operating the controlled environments","participant": "assigned external interaction partner"}` | object, actor labels to descriptions | World cast exposed to context. Use short stable labels. Changing or adding descriptions affects prompts and world interpretation, not system authorization. | [engine.py](../celine/engine.py) |
| `actors.*` | Per entry | string, actor description | Per-actor world description. Longer descriptions add context. See the shipped values for the organization and participant. | [engine.py](../celine/engine.py) |
| `heartbeat_seconds` | `60` | positive integer, seconds | Scheduler cadence. Higher reduces wakeups/DB work but worsens boundary lag. Lower improves detection granularity while increasing periodic DB traffic. | [app.py](../celine/app.py) |
| `presence_seconds` | `20` | positive integer, seconds | Throttle for publishing changing Discord presence. Increasing it reduces possible API updates and increases lag. App projection checks every two seconds. | [bridge.py](../celine/bridge.py), [app.py](../celine/app.py) |
| `horizon_days` | `90` | positive integer, civil days | Scheduling horizon for future bookings and related decisions. Higher accepts longer commitments. Lower narrows bookable dates. | [engine.py](../celine/engine.py) |
| `conversation_minutes` | `6` | positive integer, minutes | Duration for which recent conversation can occupy the activity plan. Larger allows longer routine interruption. Smaller resumes routine sooner. | [workers.py](../celine/workers.py) |
| `appointment_minutes` | `30` | positive integer, minutes | Default appointment length when omitted. Choose 5–120 minutes for accepted model proposals. Longer reservations reduce free windows. | [language.py](../celine/language.py), [engine.py](../celine/engine.py) |
| `interruption_chance` | `0.002` | number 0–0.01, probability per eligible draw | Higher increases chance of required stochastic interface checks conflicting with commitments. Zero disables this stochastic path, not deterministic conflicts. | [engine.py](../celine/engine.py) |
| `interruption_minutes` | `20` | positive integer, minutes | Length of the interruption window. Higher can overlap more meetings. lower restores availability sooner. | [engine.py](../celine/engine.py) |
| `quiet_hours` | `[0,8]` | list of two civil hours 0–23, end exclusive | Suppresses discretionary outreach during the interval. Wrap through midnight by giving start greater than end. Equal hours produce an empty interval. Participant preferences can override it. | [world.py](../celine/world.py), [checkins.py](../celine/checkins.py) |
| `quiet_hours[0]` | `0` | integer 0–23, start hour | Moves the start of the quiet window. Example 22 with end 8 suppresses evening and early morning outreach. | [world.py](../celine/world.py) |
| `quiet_hours[1]` | `8` | integer 0–23, end hour | Moves the end of the quiet window, excluded from the interval. Extend it to preserve more morning quiet. | [world.py](../celine/world.py) |
| `proactive` | `true` | boolean | Master permission for discretionary contact. false prevents applicable initiated sends. Authorized replies and obligations use their own gates. | [engine.py](../celine/engine.py), [workers.py](../celine/workers.py) |
| `personal_checkins` | `true` | boolean | Allows the personal check-in policy to propose outreach. false disables that policy while other discretionary paths still follow their individual flags. | [checkins.py](../celine/checkins.py) |
| `checkin_cooldown_hours` | `96` | nonnegative number, hours | How long between eligible check-in sends. Raise to reduce frequency. Zero removes that specific timed gate, not preferences or reciprocity checks. | [checkins.py](../celine/checkins.py) |
| `checkin_threshold` | `0.45` | number 0–1, score | Eligibility floor on the blended relationship/evidence score. Raise for more selective contact. Zero removes this floor but leaves score-scaled probability and other gates. | [checkins.py](../celine/checkins.py) |
| `checkin_chance` | `0.85` | number 0–1, multiplier | Scales the score in the per-participant-day random test. Raise for more eligible check-ins. Zero always fails the stochastic test. | [checkins.py](../celine/checkins.py) |
| `study_outreach_chance` | `0.8` | number 0–1, probability | Conditional seeded study-outreach test alongside retention, preference and recency gates. Zero suppresses that proposal path. | [engine.py](../celine/engine.py) |
| `study_outreach_cooldown_hours` | `24` | nonnegative number, hours | Bounds repeated study-related contact. Raising spaces out future outreach. Zero removes the time gap but leaves the other gates. | [engine.py](../celine/engine.py) |
| `memory_limit` | `8` | positive integer, records | Maximum requested memory items in applicable context assembly. Increase to expose more evidence, subject to packing limits. Decrease for smaller prompts and less breadth. | [memory.py](../celine/memory.py), [workers.py](../celine/workers.py) |
| `context_characters` | `30000` | positive integer, serialized characters | Budget for ordinary packed context. Lower can omit optional history or reject when essential data cannot fit. Higher increases token and reservation pressure. Visual paths have a 96,000-character floor. | [language.py](../celine/language.py) |
| `retry_limit` | `8` | positive integer, attempts | Worker-level bound for eligible inbox/outbox retries. Larger values can survive longer failures but increase time and cost. One eliminates subsequent attempts under that bound. | [workers.py](../celine/workers.py) |
| `temperature` | `0.8` | finite nonnegative number, sampling parameter | Higher increases variability on routes that accept it. Zero requests low variation without guaranteeing determinism. Hosted adapters may use provider defaults for model compatibility. | [language.py](../celine/language.py), [inference.py](../celine/inference.py) |

## Daily routine

| Setting | Shipped JSON | Type, range and unit | How to tune it | Implementation |
| --- | --- | --- | --- | --- |
| `presence_variants` | `{"read": ["a bookmark in the white room","another chapter"],"review": ["the org.'s marginal notes","sorting through study notes"],"rest": ["a quiet stretch between sessions","taking the room at its word"],"talk": ["replying to pending texts and stuff","checking my inboxes real quick"],"waiting": ["keeping a little time aside"],"session": ["on the org.'s clock"],"sleep": ["lights down in the research room"],"exercise": ["counting another set"],"meal": ["a break for the tray"],"check": ["waiting on the interface check"]}` | object, activity ID to list of strings | Variations affect public presence text only. More choices increase variety without inference or slot changes. Empty object restores each activity's label. | [world.py](../celine/world.py) |
| `presence_variants.*` | Per entry | list of strings, presence choices | Add short labels for an activity. Empty list uses its default label. Choices are seeded by activity start time. | [world.py](../celine/world.py) |
| `activities` | `{"sleep": ["sleeping","invisible",80],"meal": ["having a meal","idle",25],"review": ["reviewing study notes","idle",20],"read": ["reading","idle",15],"draw": ["working on a drawing","idle",18],"rest": ["taking a break","online",10],"exercise": ["exercising","idle",20],"session": ["occupied with an org. assessment","dnd",90],"check": ["in a required interface check","dnd",100],"waiting": ["available to talk","online",70],"talk": ["in conversation","online",70]}` | object, activity ID to tuple | Activity catalog required by routine and scheduler. Configure labels and presence statuses without renaming IDs relied on by the engine (sleep, session, check, waiting, talk and other reserved activities). | [world.py](../celine/world.py), [engine.py](../celine/engine.py) |
| `activities.*` | Per entry | three-item tuple, label/status/priority | Use all three values in order. Unknown activity IDs in windows are rejected. Extra catalog entries do not give an activity new behavior. | [world.py](../celine/world.py) |
| `activities.*[0]` | Per entry | string, public label | Status message when no presence variant is selected. Shorter text fits Discord presence more easily. | [world.py](../celine/world.py) |
| `activities.*[1]` | Per entry | string, Discord status | Use online, idle, dnd or invisible for documented presence behavior. Unrecognized values can fall back in the bridge. | [world.py](../celine/world.py), [bridge.py](../celine/bridge.py) |
| `activities.*[2]` | Per entry | number, relative priority | Higher priority protects a slot against ordinary interruptions. At 70 or above the routine is unavailable to ordinary appointment scheduling. use lower values for discretionary time. | [world.py](../celine/world.py), [engine.py](../celine/engine.py) |
| `windows` | `[["00:00",{"rest": 1}],["00:30",{"sleep": 1}],["08:00",{"meal": 1}],["08:30",{"read": 3,"review": 2,"exercise": 1}],["10:00",{"session": 1}],["11:00",{"review": 3,"rest": 2}],["12:30",{"meal": 1}],["13:00",{"rest": 2,"read": 3,"exercise": 1}],["16:00",{"review": 3,"read": 1}],["18:00",{"meal": 1}],["18:30",{"read": 4,"rest": 2,"review": 1}],["22:30",{"rest": 2,"read": 1}]]` | nonempty list, ordered local boundaries | First start must be 00:00. Each window lasts until the next start, with the final window ending at the next midnight. Duplicate or out-of-order starts are rejected. | [world.py](../celine/world.py) |
| `windows[]` | Per entry | two-item tuple, boundary and weight map | Choose [time, {activity: weight}]. A singleton map fixes the activity for the window. multiple options are drawn in seeded 35–75 minute slots. | [world.py](../celine/world.py) |
| `windows[][0]` | Per entry | time string, local wall clock | Move the start to lengthen or shorten neighboring windows. Nonexistent DST starts advance to the next valid minute. Repeated times during the autumn transition use the earlier instant. | [world.py](../celine/world.py) |
| `windows[][1]` | Per entry | nonempty activity weight map | Positive finite weights for catalog activities. Equal scaling leaves ratios unchanged. The last eligible activity is excluded from the next multichoice draw. | [world.py](../celine/world.py) |
| `windows[][1].*` | Per entry | positive number, relative weight | Increase a single activity's share among currently eligible choices. Remove a map entry to exclude it. Zero is rejected. | [world.py](../celine/world.py) |


## Profiles and explicit overrides

The shipped JSON is the complete base for all seven profiles. Every field omitted from the comparison table keeps its exact shipped recommendation, including every setting in world.json. The monthly figures use modeled steady operation, with the measured dialogue-token scale and estimated output described in the [resource model](../docs/resource-model.md).

| Profile | Attempts/day | Monthly input / output | Gemini estimate | OpenAI estimate | Illustrative USD cap/day and month | Operating differences |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| Cloud Economy | 23.97 | 2.96M / 0.19M | $1.03 | $3.08 | $0.16 / $5 | One RSS session per day. Autonomous web and video sessions are disabled. Retention, reflection and dreams stay eligible. |
| Balanced | 67.65 | 8.17M / 0.47M | $2.75 | $8.26 | $0.50 / $15 | General-purpose call allowances sized for moderate conversation and independent study. |
| Local Inference | 67.65 | 8.17M / 0.47M | — | — | Local only | Uses Balanced call allowances and zero hosted inference. Size weights and KV cache for the available hardware. |
| High Autonomy | 64.51 | 7.84M / 0.56M | $2.79 | $8.38 | $0.50 / $15 | Seven active goals and three starts per day, with more room for autonomous appraisals and consolidation. |
| Research Intensive | 74.98 | 9.11M / 0.68M | $3.30 | $9.89 | $1 / $30 | Four RSS, two web and two video sessions per day, with research depth four. Web and video need separate keys. |
| Interaction Intensive | 249.33 | 29.79M / 1.56M | $9.79 | $29.37 | $3.30 / $100 | Designed for 60 modeled turns/day with extra optional capacity. Measure queue delay during bursts. |
| Full Multimodal | 129.93 | 19.90M / 1.48M | $7.19 | $21.58 | $3.30 / $100 | Allows 20 visual model calls and 24 renders/day. Configure vision, renderer and optional CUDA voice separately. |


| Variable | Shipped default | Economy | Balanced | Local | High autonomy | Research | Interaction | Multimodal |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `daily_interaction_calls` | `1200` | 34 | 104 | 104 | 65 | 60 | 357 | 155 |
| `daily_optional_calls` | `160` | 10 | 26 | 26 | 24 | 25 | 108 | 99 |
| `daily_background_calls` | `80` | 15 | 32 | 32 | 47 | 89 | 32 | 40 |
| `daily_reflection_calls` | `60` | 14 | 18 | 18 | 30 | 30 | 25 | 25 |
| `daily_autonomous_calls` | `32` | 15 | 26 | 26 | 70 | 53 | 38 | 38 |
| `review_interval_minutes` | `15` | 15 | 15 | 15 | 15 | 15 | 15 | 15 |
| `memory_limit` | `8` | 8 | 8 | 8 | 8 | 8 | 8 | 8 |
| `context_characters` | `30000` | 30000 | 30000 | 30000 | 30000 | 30000 | 30000 | 30000 |
| `daily_new_goals` | `2` | 2 | 2 | 2 | 3 | 2 | 2 | 2 |
| `max_active_goals` | `5` | 5 | 5 | 5 | 7 | 5 | 5 | 5 |
| `research_depth` | `3` | 3 | 3 | 3 | 3 | 4 | 3 | 3 |
| `rss_sessions` | `2` | 1 | 2 | 2 | 2 | 4 | 2 | 2 |
| `visual_daily_model_calls` | `12` | 12 | 12 | 12 | 12 | 12 | 12 | 20 |
| `visual_daily_renders` | `16` | 16 | 16 | 16 | 16 | 16 | 16 | 24 |
| `visual_enabled` | `false` | false | false | false | false | false | false | true |
| `web_sessions` | `1` | 0 | 1 | 1 | 1 | 2 | 1 | 1 |
| `youtube_sessions` | `2` | 0 | 2 | 2 | 2 | 2 | 2 | 2 |


Choose a text model that reliably returns complete JSON and grounded verdicts. A 32K route fits the sampled ordinary messages. Start with 128K for general hosted use and consider 256K or a larger supported context for detailed drawings and multilingual input. Confirm the model's input and output ceilings. For local use, measure prompt fit, GPU memory and queue delay on your own hardware. Full Multimodal uses separate vision and drawing capabilities, and CUDA voice has its own compute requirements.

### Applying a preset

The [presets.json](presets.json) file contains validated overrides. From the repository root, create the complete profile JSON in a fresh directory and back up your current settings before applying it:

```sh
python tools/config_profile.py cloud-economy --output ./my-celine-config
cp config/cognition.json ./my-celine-config/original-cognition.json
cp config/world.json ./my-celine-config/original-world.json
cp ./my-celine-config/cognition.json config/cognition.json
cp ./my-celine-config/world.json config/world.json
docker compose up -d --build celine-discord-gateway
```

For Full Multimodal, set `CELINE_VISUAL_ENABLED=true` in `.env` to match the preset. An explicit environment setting overrides that JSON flag. Configure hosted credentials, tariffs and budget limits through the [inference setup guide](../docs/inference.md). You can also edit the shipped JSON files directly.

Check profile loading and recursive reference coverage with `python -m unittest tests.test_config_reference`.
