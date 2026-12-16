# Product positioning and feature coverage

## Strategy

Position CELINE as a persistent character simulation experienced through Discord. The key differentiator is causal continuity: private experiences, state, research and intentions can precede and influence communication. Avoid claiming unique market ownership of persistence, memory, proactive messages or agency.

Primary audience: character-AI users dissatisfied with interaction-driven continuity, and local-model enthusiasts comfortable operating a service. Secondary audience: agent simulation developers, interactive narrative designers and researchers interested in causal state and evaluation. The technical deployment requirements narrow the immediate audience.

The previous README leads with the scheduler and database and concentrates on appointment mechanics. The reconstructed page leads with the experience, then demonstrates independent research, state-dependent decisions and commitments before explaining implementation. This is a positioning hypothesis, not measured conversion uplift.

Market comparison should use architectural patterns rather than blanket competitor claims. Relevant further research targets include [Kindroid documentation](https://docs.kindroid.ai/), [SillyTavern documentation](https://docs.sillytavern.app/), [Character.AI](https://character.ai/) and the research paper [Generative Agents](https://arxiv.org/abs/2304.03442). SillyTavern's [World Info documentation](https://docs.sillytavern.app/usage/core-concepts/worldinfo/) describes dynamic prompt injection and optional vector matching; this makes lore and retrieval alone insufficient differentiators. Park et al.'s [Generative Agents research](https://research.google/pubs/generative-agents-interactive-simulacra-of-human-behavior/) reports that observation, planning and reflection contribute to believable simulated behavior; these mechanisms are not unique to CELINE. Position around the specific combination of persistent calendar, independently produced evidence, sealed decisions and Discord delivery. No representative community sentiment or comprehensive commercial competitor audit was established.

## Coverage matrix

Paths are repository-relative. Evidence includes inspected module definitions, configuration, documented behavior and test definitions; not all implementation bodies were independently audited.

| Capability group | Evidence | README placement |
| --- | --- | --- |
| Seeded routines, clock, priorities, local time, needs | celine/world.py, celine/engine.py, celine/autonomy.py, config/world.json | Have a day of her own; How it works |
| Protected activity, voluntary action, resumption | celine/workers.py, celine/mental_state.py, tests/test_mental_state.py, docs/subjective-state.md | Have a day of her own; Interpret the same message |
| Catch-up, historical policy, presence | celine/engine.py, celine/world.py, tests/test_pipeline.py, operator guide | Have a day of her own |
| Assessment stimuli, uncertainty, matched trials | celine/world_experience.py, migrations/007_causal_continuity.sql, tests/test_mental_state.py | Develop interests |
| Goals, needs, research and private outcomes | celine/autonomy.py, celine/experience.py, docs/cognition.md | Develop interests; How it works |
| Feed, YouTube and optional web discovery | config/cognition.json, docker-compose.yml, celine/experience.py, docs/cognition.md | Develop interests; Share more than text |
| Motive, intention and source continuation | migrations/007_causal_continuity.sql, celine/workers.py, docs/cognition.md | Develop interests; Receive a message |
| Scoped facts, corrections, context and embeddings | celine/memory.py, celine/knowledge.py, docs/cognition.md, tests/test_pipeline.py | Remember what matters |
| Reflection, retention and associations | celine/reflection.py, config/cognition.json, docs/cognition.md | Remember what matters |
| Attention, motivation, affect, recall, concerns, impressions | celine/mental_state.py, docs/subjective-state.md, tests/test_mental_state.py | Interpret the same message |
| Evidence-linked belief revisions | celine/knowledge.py, tests/test_mental_state.py, docs/cognition.md | Develop interests |
| Appointment scheduling, ambiguity, attendance, conflicts, cancellation, interruption | celine/engine.py, celine/world.py, tests/test_pipeline.py | An evening; Make plans |
| Study outreach, personal check-ins, quiet hours, cooldowns, reciprocity, topic ledger | config/world.json, config/cognition.json, tests/test_pipeline.py, operator guide | Receive a message |
| Image observation, links, caption and audio limitations | celine/experience.py, docs/cognition.md, docker-compose.yml | Share more than text |
| Discord DM/server, authorization, webhook, presence and reconnect | docker-compose.yml, operator guide, tests/test_pipeline.py | Have a day; Share more than text; Privacy |
| Model routing, grammar, validation and structured decisions | docs/cognition.md, docs/subjective-state.md, config/cognition.json | How it works |
| Journal, migrations, leases, checkpoints, outbox, nonce and receipts | migrations/007_causal_continuity.sql, celine/workers.py, docs/cognition.md, tests/test_pipeline.py | How it works |
| Provider health, diagnostics, budgets, smoke and inspection | config/cognition.json, docker-compose.yml, docs/cognition.md | How it works; Get started |
| Identity and voice, routine and policy customization | config/identity.v1.json, config/world.json, config/cognition.json | Make the simulation your own |
| Erasure, participant/channel isolation, external data lifecycles | docs/cognition.md, docs/subjective-state.md, operator guide | Privacy and limitations |
| Installation, network options, model configuration, backup and extension | docker-compose.yml, preserved operator guide | Get started; Documentation |
| Regression tests and fixture simulations | tests/test_pipeline.py, tests/test_mental_state.py, docs/cognition.md | Evidence, not just promises |

## Adoption barriers and excluded claims

- Repository metadata indicates private visibility. Public GitHub discovery and external contributions are not currently available to general visitors. No LICENSE file was found at the root path checked; confirm licensing before marketing as open source.
- Docker, PostgreSQL, Discord provisioning and model hosting require operator knowledge. Do not call this a one-click install.
- The documented 69-test result belongs to the repository's prior verification, not a new test run for this documentation change. No live model transcript or new production deployment was captured.
- Do not assert consciousness, genuine emotions, human-level realism, perfect factual grounding, unlimited memory, fully watched videos, guaranteed outreach or exclusive market superiority.
- Diagrams are conceptual Mermaid flows based on documented architecture, not screenshots. Rendering was not tested in the GitHub UI.
- No application code was changed. The previous README is preserved in the operator guide with relative links adjusted. Full tree enumeration and exhaustive source-body review were not available in this pass; coverage is broad but not certified exhaustive.
