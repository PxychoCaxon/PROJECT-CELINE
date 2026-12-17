# CELINE observatory verification

**Historical verification — 15 December 2026.** Results, screenshots, image hashes and acceptance limitations refer to the recorded local candidate, not a new run against current `main`. Use the [operator guide](operator-guide.md) and [architecture](observatory.md) for current instructions. Baseline-dependent reproduction commands require the archived source or images described below.

15 December 2026 · Local Docker Desktop, Linux gateway image, PostgreSQL 17 and Chromium. Release acceptance remains open.

## Revisions

The supplied directory had no .git metadata. Both git rev-parse HEAD and git status reported that it was not a Git repository. No commit SHA can be attributed to these files. The pre-change source archive is local at `%TEMP%\celine-pre-observatory.tar`, excluding .env and Python caches. SHA-256 is `56072A1D4000BFE145EFEB04473C962095ECC6431CC363E2B5F4B0960A341A1E`. The machine-local archive is temporary. Preserve it outside the temporary directory for long-term reproducibility.

| Runnable revision | Local Docker image ID |
| --- | --- |
| cel-observe:baseline | sha256:9a681c7c1fcb0fc45a8883232c4e872b0e5f86f03ac924b785392cfead6f1a83 |
| cel-observe:candidate | sha256:70dc66f642c7931b783522e967d6987775314c36f03ad70730605ab1e1d84979 |

No installed gateway, user .env, existing migration or live participant database was modified. Images were built with the normal Dockerfile. Disposable containers ran on an internal network with no published ports, no external provider access and explicit test credentials. The test containers and network were removed after verification.

## Results

| Check | Evidence |
| --- | --- |
| Before changes | 132 tests in 49.830 s, 127 passed and 5 skipped |
| Final gateway with renderer | 141 tests in 57.729 s, 138 passed and 3 skipped. Includes 9 observatory tests |
| Audio | The two skipped AudioPipelineTest cases passed separately in the installed voice image with updated source mounted read-only and networking disabled |
| Remaining skip | Combined live LLM and renderer test requires an explicitly provisioned model endpoint |
| Restart | Separate prepare and recover containers passed for conversation, voice memory, reading, reservation and reflection |
| Behavior | Existing counterfactual runs for seeds 17 and 83 and the institutional counterfactual for seed 17 exited successfully on an intermediate build. They use fixtures |
| Browser | All major pages at 1440 × 960 and 390 × 844, including live execution, atlas, a flow, record details, search, masking, replay, retained PNG and editable download. Final harness reported no page exceptions, failed HTTP responses or document-width overflow |
| Static checks | Ruff checks on the observatory package, new tests and Python helpers, and Node syntax checks on browser modules and test script passed |

One intermediate suite run had an outbound assertion failure at test_cognition.py line 231 while a separate browser gateway shared that database. The gateway and test worker contend for advisory lock 797004 across schemas. This is a plausible explanation, not a proven root cause. With the gateway stopped, all enabled cases passed in the rerun of that revision and in the later renderer-enabled suite. Always use an isolated database for the suite.

### Historical compatibility and privacy

The pre-change image applied the original migrations to an empty test database. The packaged gateway started against that schema. A separate pre-change seed 17 fixture exercised 30 simulated days with 30 assessments, 24 development revisions, three research threads, 23 deferrals, four fulfilled intentions and no duplicate deliveries. Browser checks used that retained schema. A pre-change renderer fixture additionally queued and rendered the retained flowchart via the real isolated renderer. The simulated dates can extend past the host clock. The displayed Discord and provider failures reflect blocked egress. None of this fixture data ships in the production world.

The automated legacy case creates linked memory, question, intention, goal and artifact records, verifies migration idempotence and owner read access, runs the real forget command and checks erased records and search results. No observatory schema migration exists. Other tests exercise every catalog query inside a read-only transaction, snapshot invariance, permission separation, origin rejection, malformed field and table selection, credential scrubbing, rate and body limits, response pagination, cancellation, exception handling, empty checks, ring bounds, concurrent stages and stream cursor recovery. These checks do not exhaustively audit all possible private content, race conditions or interactions with browser history. A view or diagnostics key provides no participant-specific access.

### Visual evidence

Review [desktop contact sheet](observatory-shots/desktop-contact.png), [mobile contact sheet](observatory-shots/mobile-contact.png) or the [full-resolution images](observatory-shots/). Representative interactions include [overview](observatory-shots/1440-Overview.png), [memory provenance](observatory-shots/detail-memory.png), [decision](observatory-shots/detail-decision_trace.png), [question](observatory-shots/detail-research_question.png), [intention](observatory-shots/detail-intention.png), [replay](observatory-shots/replay.png), [creative revision](observatory-shots/detail-artifact.png) and [phone trends](observatory-shots/390-Development.png). Captures came from the gateway itself. Review of earlier captures led to a smaller mobile constellation, more compact state summaries, rounded list measurements, separate domain plots and fewer interest cards ahead of questions. Dense filters, graph labels at phone scale and complex JSON still merit independent accessibility and usability review.

## Performance

The inbox microbenchmark uses the existing DatabaseCase, ten warm-up messages and 100 timed inbox calls per condition. It uses fixture interpretation and a real database. Connected clients consume the actual SSE endpoint and fetch committed snapshots. They are HTTP clients in the benchmark loop, not full browsers. The baseline microbenchmark before implementation measured median 13.72 ms and p95 15.57 ms.

| Paired run, p95 in ms | Baseline | Enabled, no observer | One | Three |
| --- | ---: | ---: | ---: | ---: |
| Initial comparison | 16.35 | 17.32 | 17.17 | 21.15 |
| After reducing repeated span scrubbing | 16.51 | 17.51 | 17.58 | 18.98 |
| Isolated repeat 1 | 17.45 | 16.99 | 18.89 | 16.93 |
| Isolated repeat 2 | 21.59 | 17.19 | 20.17 | 17.54 |
| Isolated repeat 3 | 17.19 | 16.94 | 17.16 | 18.61 |

The first two single-observer comparisons regressed by 5.04% and 6.51% using unrounded values. Subsequent paired results vary in sign. The under-5% latency target is **unconfirmed**. Serialization, snapshot queries and client scheduling share the event loop and test database. Baseline variance is material and a single dominant cost has not been isolated. Improvements included bounded reads, no persistence for idle checks, incremental delivery of completed runs and avoiding repeated string scanning of fixed-schema stage metadata. The benchmark used the same test workload throughout. Final settings and coverage-label edits followed the latency runs.

With 100,000 fixture events, individual HTTP tests on the final build measured snapshot 7.52 ms, first ledger page 4.89 ms and first event page 4.49 ms. One concurrent stage update reached the local stream client in 251.16 ms. This measures runtime observation, not the full commit-to-browser path. There is no idle HTTP widget polling. Large global text searches, exact counts and reverse references may still scan records. Static assets total about 80 KB uncompressed. CPU, browser heap, query volume, slow readers under sustained load, external inference latency, simultaneous research and conversation under observation and full GPU workloads have not been profiled. The passive routes call neither inference nor transport adapters. Production side-effect counts were not measured.

## Reproduction

Run from the project root with Docker Desktop and PowerShell. Use a new test network and database only. The existing `python tools/test.py` runner also covers restart and behavioral tests on a fresh database. It builds its own test tag. These commands use the preserved baseline image or one built from the archived baseline directory.

```powershell
docker build -t cel-observe:candidate .
docker network create --internal cel-observe-test
docker run -d --rm --name cel-observe-db --network cel-observe-test -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=celine_test postgres:17
docker build -t cel-observe:renderer renderer
docker run -d --rm --name cel-observe-render --network cel-observe-test --read-only --tmpfs /tmp --shm-size 256m -e CELINE_VISUAL_ENABLED=true cel-observe:renderer
docker exec cel-observe-db pg_isready -U postgres
$db = 'postgresql://postgres@cel-observe-db/celine_test'
docker run --rm --network cel-observe-test -e CELINE_TEST_URL=$db -e CELINE_TEST_RENDERER=http://cel-observe-render:8080 cel-observe:candidate python -m unittest discover
foreach ($n in -1,0,1,3) {
  $image = if ($n -eq -1) { 'cel-observe:baseline' } else { 'cel-observe:candidate' }
  Get-Content tools/observe_benchmark.py | docker run --rm -i --network cel-observe-test -e CELINE_TEST_URL=$db -e OBSERVERS=$n $image python -
}
Get-Content tools/observe_history.py | docker run --rm -i --network cel-observe-test -e CELINE_TEST_URL=$db cel-observe:baseline python -
```

Set $schema to the printed trial schema. The history helper intentionally retains that test schema for the following browser run. The fixture hostname and database are fixed for safety. Use a unique temporary test key.

```powershell
$key = [guid]::NewGuid().ToString('N')
Get-Content tools/observe_artifact.py | docker run --rm -i --network cel-observe-test -e TEST_SCHEMA=$schema -e CELINE_TEST_RENDERER=http://cel-observe-render:8080 cel-observe:baseline python -
docker run -d --rm --network cel-observe-test --name cel-observe-app -e "DATABASE_URL=${db}?search_path=$schema" -e CELINE_OBSERVATORY_OWNER=$key -e DISCORD_BOT_TOKEN=isolated-dummy-gateway-key -e CELINE_ALLOWED_USER_ID=7 -e CELINE_LLM_URL=http://disabled.invalid -e MODEL_TIMEOUT=5 cel-observe:candidate
Get-Content -Raw tools/observe_browser.cjs | docker run --name cel-observe-browser -i --network container:cel-observe-app -e TEST_KEY=$key -e TEST_HISTORY=1 -e TEST_ARTIFACT=1 --entrypoint node cel-observe:renderer -
docker cp cel-observe-browser:/tmp/shots ./inspection-captures
docker container rm cel-observe-browser
docker stop cel-observe-app cel-observe-db cel-observe-render
docker network rm cel-observe-test
```

## Engineering assessment

| Criterion | Provisional points | Basis |
| --- | ---: | --- |
| Truthfulness | 17/20 | Bounded recorded stages, durable evidence and separate world time. Several mechanism outcomes require a manual lookup |
| Observability | 14/20 | 51 projected tables and 23 diagrams. Stage-level coverage is partial and the trace ring ends at restart |
| Interaction | 10/15 | Deep links, text alternatives, search, dates and comparison. Some pages still share generic record filters |
| Visual craft | 11/15 | Local OLED theme, SVG, responsive desktop and mobile captures. Small labels and dense controls remain |
| Discoverability | 10/15 | Explicit evidence walks, questions, association exploration and digest. No independent usability study |
| Efficiency | 2/5 | Bounded rings and fast sample reads. Latency target remains unresolved |
| Distribution | 4/5 | Packaged in the gateway and cold-started against test PostgreSQL. Full live installation was not exercised |
| Maintainability | 3/5 | Shared budget definitions and explicit catalog. Manual atlas definitions and a large browser module require upkeep |

Provisional total **71/100**. These are engineering judgments. Security, historical compatibility and functional gates require additional release review. No independent user response evidence is available.

Further gaps include automatic graph clustering, precise skipped-branch instrumentation, detailed stages for voice, institutional and startup paths, complete configuration defaults and validation ranges, a unified calendar of future commitments and routine windows, broader longitudinal comparisons, persistent crash trace recovery and exhaustive deletion, slow-stream and outage testing. The present implementation is a working integrated candidate with incomplete production acceptance.
