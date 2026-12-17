# Universal inference release verification

**Historical release record — universal inference.** The counts and branch/commit identifiers below describe that implementation's recorded verification, not a fresh test of current `main`. For routine setup and live smoke checks, use [inference](inference.md) and [operations](../OPERATIONS.md). Related records: [behavioral investigation](behavioral-investigation.md) and [Observatory verification](observatory-verification.md).

Source branch `feat/bundled-postgresql`, starting commit `797b57d606eeba74858b7c56e0541a40b025b080`. The implementation keeps the original PostgreSQL deployment mode and shipped JSON defaults. Migration 015 adds the inference-attempt ledger and a nullable memory embedding-space field. Route-specific credentials and usage are isolated from cognitive data and the renderer.

| Check | Verification |
| --- | --- |
| Local, OpenAI, Anthropic, Gemini, OpenRouter, compatible endpoints | Controlled HTTP fixtures verify request/authentication shape, structured and plain outputs, streaming, usage and optional modalities. No authenticated live requests were made. |
| PostgreSQL 17.12 application tests | `python -m unittest discover -q` ran 158 tests, with 153 passing and five live renderer, model or voice tests skipped. A subsequent 18-test targeted run including the mixed-provider PostgreSQL dispatch test passed in full. |
| Budget admission and migration | Real PostgreSQL tests cover concurrent reservations, idempotent settlement, uncertain outcomes, UTC rollover, DST/local call dates, foreground capacity, and applying the new migration twice on the prior schema. |
| Explicit restart | `python -m tests.restart_fixture prepare` and `python -m tests.restart_fixture recover` passed in distinct processes against the same database. |
| 1-, 7- and 30-day behavior | Participant-present and absent fixtures ran for seeds 17 and 83, with zero duplicate deliveries, budget violations or unsupported source links. The 30-day comparison and token percentiles are in the [resource model](resource-model.md). |
| Documentation and presets | `python -m unittest tests.test_config_reference` verifies recursive configuration coverage, shipped defaults and seven loadable profiles. |
| Compose configurations | Docker Compose 2.40 parsed bundled, bundled + voice, external, external + voice, and a hosted route without GPU or local URL. Hosted credentials appeared only in the gateway environment. |
| Container runtime | The local Docker daemon could not create its Unix socket in the execution environment. PostgreSQL and Compose configuration checks ran independently. The release validation workflow runs the existing Docker-based deployment and runtime tests on a GitHub runner. |
| Live installation and provider billing | Require an authorized installation and a bounded live inference budget. |

The original month-long checkpoint fixture could recurse indefinitely when it started at the last minute of a local day. It now selects an available reading interval before that day's final slot while preserving its failure, consolidation and commitment assertions. The corrected test passes on PostgreSQL 17.

Relevant commands, given Docker available:

```sh
python tools/test_deployment.py
python tools/test.py
python -m unittest tests.test_config_reference
node --check celine/observatory/static/app.js
git diff --check
```

Use the [inference setup guide](inference.md) for deployment, authorized smoke tests and rollback.
