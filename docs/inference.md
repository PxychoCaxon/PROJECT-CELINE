# Configuring inference

**Scope:** provider routes, model selection, credential isolation, context admission and hosted spend limits. Begin with [base installation](../OPERATIONS.md#first-time-installation); use the [resource model](resource-model.md) for workload estimates. Preserve the database mode, Compose project name, existing volume names and any selected override files when following commands in this guide. A bare `docker compose` command assumes the correct `COMPOSE_FILE` list is already configured in `.env`.

CELINE stores its world, conversations, commitments and memory in PostgreSQL. Change the inference route by editing the gateway environment and recreating the gateway in the same Compose project. Keep the existing database mode and volume.

## Local setup

Set `CELINE_LLM_URL` to a reachable OpenAI-compatible base such as `http://model-server:8000/v1`. The container's loopback is private to that container. Set `CELINE_MODEL` to the served identifier, or omit it to use local `GET /models` discovery. Existing KoboldCpp grammar controls and local JSON/stream compatibility retries remain available. A local server should be under your control. Route a remote metered compatible server through `openai-compatible`.

## Hosted setup

Add the following to private `.env` after configuring Discord and selecting the database mode. The example uses an explicit Gemini model and illustrative operational limits. Verify current prices for your account and model before entering them.

```dotenv
CELINE_LLM_PROVIDER=google
CELINE_MODEL=gemini-3.1-flash-lite
CELINE_LLM_API_KEY=
CELINE_INFERENCE_DAILY_USD=0.16
CELINE_INFERENCE_MONTHLY_USD=5
CELINE_INFERENCE_ROUTES='{"primary":{"context_tokens":131072,"input_usd_per_million":0.25,"output_usd_per_million":1.50}}'
MODEL_TIMEOUT=45
```

Enter your key privately. Leave `CELINE_LLM_URL` empty to use the official base or supply a trusted HTTPS base explicitly. Cloud dialogue needs no local GPU. Enabling any hosted route can send authorized conversation excerpts, retained facts, world state and supported media to the selected provider. Review its data policies for your account. Config keys belong only on the gateway. An API key is never part of the JSON route metadata.

| Provider identifier | Default base | Text / stream | Structured proposals | Vision | Embeddings | HTTP WAV | Model IDs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `local` | Set URL | Chat Completions | JSON and optional KoboldCpp grammar | Model-dependent | Explicit embedding model | Explicit audio model | Local discovery available |
| `openai` | `https://api.openai.com/v1` | Chat Completions | JSON object mode | Opt in | Opt in | Opt in | Explicit |
| `anthropic` | `https://api.anthropic.com/v1` | Messages | Prompted JSON and application validation | Opt in | Unavailable | Unavailable | Explicit |
| `google` | `https://generativelanguage.googleapis.com/v1beta` | GenerateContent | JSON MIME type and application validation | Opt in | Opt in | Unavailable | Explicit |
| `openrouter` | `https://openrouter.ai/api/v1` | Chat Completions | Model-dependent JSON mode | Opt in | Opt in | Unavailable | Explicit |
| `openai-compatible` | Set HTTPS URL | Chat Completions | Model-dependent JSON mode | Opt in | Opt in | Opt in | Explicit |

The text transports are exercised with local HTTP contract fixtures. Individual provider/model combinations require live validation. Provider model discovery is exposed as a local capability. A hosted smoke check reports route configuration without sending paid traffic. OpenRouter requests disable provider fallback and require support for requested parameters. Model-specific incompatibilities surface through existing CELINE failure paths and diagnostics.

[OpenAI Chat API](https://platform.openai.com/docs/api-reference/chat) · [Anthropic Messages API](https://platform.claude.com/docs/en/api/messages/create) · [Gemini API](https://ai.google.dev/api/generate-content) · [OpenRouter API](https://openrouter.ai/docs/api/reference/overview)

## Separate routes

Use the JSON object in `CELINE_INFERENCE_ROUTES` to set `primary`, `reading`, `reflection`, `embedding`, `vision` or `audio`. The JSON `primary` may override the ordinary provider, model and URL variables. A reading route handles discovery, background reading and participant-shared reading. With `optional_models=false`, text tasks use the primary route and optional modalities stay off.

Each route accepts `provider`, `url`, `model`, `capabilities`, `context_tokens`, `image_tokens`, `input_usd_per_million`, `output_usd_per_million`, and `audio_usd_per_minute`. The provider and endpoint normally inherit. The same provider and endpoint may also reuse the primary credential. An independently configured endpoint never inherits that key. Use `CELINE_READING_API_KEY`, `CELINE_REFLECTION_API_KEY`, `CELINE_EMBEDDING_API_KEY`, `CELINE_VISION_API_KEY` or `CELINE_AUDIO_API_KEY` to set a credential for the corresponding route. Model-specific metadata inherits only for the same model. All hosted routes require a model ID and positive applicable prices. An embedding model needs an input rate; a WAV model needs a duration rate. Vision needs a model-specific worst-case token allowance for one normalized image. Set `context_tokens` to a conservative combined input/output capacity no larger than the model's documented limit.

A mixed example with hosted dialogue and local embeddings:

```dotenv
CELINE_LLM_PROVIDER=openai
CELINE_MODEL=gpt-5.4-mini
CELINE_LLM_API_KEY=
CELINE_INFERENCE_DAILY_USD=0.50
CELINE_INFERENCE_MONTHLY_USD=15
CELINE_INFERENCE_ROUTES='{"primary":{"context_tokens":131072,"input_usd_per_million":0.75,"output_usd_per_million":4.50},"embedding":{"provider":"local","url":"http://embedding-server:8000/v1","model":"my-embedding-model","capabilities":["embedding"]}}'
```

Legacy `CELINE_READING_MODEL`, `CELINE_REFLECTION_MODEL`, `CELINE_EMBEDDING_MODEL`, `CELINE_VISION_MODEL`, `CELINE_VISION_URL` and `CELINE_AUDIO_MODEL` remain usable. A separate vision URL when primary is hosted requires an explicit selected vision provider. On hosted routes, list optional capabilities with `capabilities`, using values among `json`, `stream`, `vision`, `embedding` and `audio` supported by the transport. A list replaces the default. Embedding and WAV inference also require their own model selection. Changing embedding routes preserves original memory records; retrieval combines lexical matches with vectors from the matching model space. Untagged legacy vectors remain compatible with the legacy local route.

The existing CUDA ASR/TTS path for Discord voice remains local. An HTTP audio route configures the independent WAV transcription API, with no effect on CUDA voice. Excalidraw render and store settings are explained in the [configuration manual](../config/README.md).

## Admission, failures and verification

- Set both `CELINE_INFERENCE_DAILY_USD` and `CELINE_INFERENCE_MONTHLY_USD` before enabling hosted routes. USD limits use UTC calendar days and months. Task call allowances in the JSON files run on the configured local calendar. Use provider-side billing controls for account-wide limits.
- Optional `CELINE_INFERENCE_DAILY_CALLS`, `CELINE_INFERENCE_DAILY_INPUT_TOKENS` and `CELINE_INFERENCE_DAILY_OUTPUT_TOKENS` cap hosted attempts and token reservations. The mixed-route concurrency policy defaults to three concurrent attempts. At most two can be background attempts, keeping capacity available for interaction. Set `CELINE_INFERENCE_CONCURRENCY` from 2 to 8. `CELINE_INFERENCE_FOREGROUND_FRACTION` reserves 25% of each USD limit for foreground traffic by default. Sustained traffic can still exhaust the total, in which case deferred jobs can resume as capacity returns or the budget resets.
- Configure token rates as upper envelopes across billed tiers, cache writes and provider markup. The gateway currently settles at the configured upper-envelope rates using reported usage and models duration-priced WAV separately. Usage can be incomplete, especially on disconnect or embeddings. Uncertain attempts consume their reservation for the dispatch period. Late provider invoices, taxes, billing in other services and other apps using the same key remain outside this estimate. Safety depends on a conservative operator tariff and bounded model output.
- Each provider attempt has a bounded timeout. Temporary failure applies a per-endpoint cooldown, observing `Retry-After` up to the configured timeout-derived maximum. Auth, balance and model errors use a five-minute pause. Workers keep existing attempts and expiry limits. No second cloud route takes over implicitly.
- Run `docker compose up -d --build` and `docker compose exec celine-discord-gateway python -m celine.admin smoke`. Inspect the authorized Observatory **Diagnostics** page (Operations panel) for counts, reported tokens, reservations, estimated expenditure and cooldowns. `python -m celine.admin capabilities` reports the configured routes. Add `--live` only if you intend to send an optional vision calibration and embedding request.
- With an intentional spend limit, send a single message from the authorized Discord account and confirm a validated reply and ledger entry. For voice or vision, verify separately using an authorized sample. A healthy Discord/DB gateway can remain live while inference is paused.
- To roll back, restore your previous environment and gateway image or checkout with the same database and project. Migration 015 only adds a ledger and nullable embedding metadata. Older code can ignore those additions. Keep a backup before upgrading and preserve the migration entries and volumes during rollback.

See [operating profiles](../config/README.md) and the [resource model](resource-model.md) for costs and assumptions.
