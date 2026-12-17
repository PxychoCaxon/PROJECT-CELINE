# Operating CELINE locally

**Scope:** read-only local Observatory access and interpreting evidence. For deployment, use [operations](../OPERATIONS.md); for provider accounting, use [inference](inference.md). The Observatory cannot perform maintenance or alter the simulation.

Follow the [installation instructions](../OPERATIONS.md#first-time-installation). The gateway packages the interface and serves it on [localhost port 8971](http://localhost:8971). Keep Compose’s loopback binding. Direct execution of the Python service listens on all interfaces for container networking. Do not run that listener on an untrusted network.

For private tailnet access, set `CELINE_OBSERVATORY_TAILSCALE_HOST` to this machine’s exact MagicDNS name ending in .ts.net without a trailing dot. Rebuild the gateway with your usual Compose files. With HTTPS enabled on the tailnet and port 443 free, run `tailscale serve --bg --https=443 http://127.0.0.1:8971`. Use the resulting HTTPS URL from an authorized tailnet device. Access keys are still required. Keep Funnel disabled. Run `tailscale serve --https=443 off` to stop sharing this listener.

## Access

Generate each credential separately with `docker run --rm python:3.12-slim python -c "import secrets; print(secrets.token_urlsafe(32))"`. Store only the keys you need in the private installation’s `.env`. Valid keys have 24–256 printable ASCII characters without outer whitespace. Use distinct URL-safe values. Duplicate keys receive the least privilege.

| Setting | Server-side permission |
| --- | --- |
| CELINE_OBSERVATORY_VIEW | Activity kind and schedule, operational health, payload-free worker state and process atlas |
| CELINE_OBSERVATORY_DIAGNOSTICS | View plus sanitized warnings, usage, aggregate queues, provider health and counters |
| CELINE_OBSERVATORY_OWNER | All retained scopes, including private conversations and memories, configuration, evidence and artifact content |

An owner is trusted with **all participants**. Never give an owner key to a participant expecting only their own history. No role can send a message, advance the world, change configuration or delete data through this interface. The existing control API has its own separate secret.

Recreate the gateway after any environment change with `docker compose up -d --build celine-discord-gateway`. Include the same voice override file and project options as your original installation. A restart interrupts live connections. Reconnect with the new key. Disconnect or reload to discard the in-memory key. The local visit timestamp survives reloads. Private record identifiers can appear in browser history. Use a separate browser profile on shared computers. Presentation masking lowers new requests to view access and clears the current display. It cannot revoke the underlying credential or erase previous history, downloaded files or captures. For a demonstration, sign in using only a view key.

## Finding evidence

1. Check the world cursor, scheduler and Discord separately. The projection is what the gateway wants to display. Discord may be offline. A scheduled world activity can coexist with idle workers.
2. Select a constellation node to open the associated records. Press Ctrl+K or Command+K to find pages and diagrams, then submit a search to include retained records and configuration keys. The browser sends no search to a model.
3. In **Processes**, open a diagram and choose Replay on an observed run. Scrub actual stage boundaries. Returned means the handler returned control. Check the durable job for its real outcome. An idle worker may have just checked an empty queue.
4. In **Intentions**, open a proposal and follow transitions, decision traces and any outbox links. An old block is the result of an earlier evaluation. Inspect the retry time before diagnosing stuck work. Check uncertain delivery before taking any manual action.
5. In **Memory**, filter by category, author, channel, concept, importance or evidence. Select a memory to explore its recorded neighborhood. Changing centers starts another bounded lookup. In **Curiosity**, distinguish open research questions from participant questions, thread expectations and assessment follow-ups. Check acquisition, examination and interpretation separately.
6. Use **Ledger** for the time explorer. Dates use inclusive UTC start and exclusive UTC end. The top bar indicates the world display zone. A minimum score limits results to scored memory, research and experience records. These measurements have different meanings. Inspect the original before drawing conclusions. Compare records of one type using the inspector. Use the event journal to see scheduler entries.
7. In **Diagnostics**, inspect the oldest queue times, leases, provider state and task totals. A measured count in Data coverage includes all retained rows for that source. The JSON button exports just the current page or selected record. Keep private exports secure. Forgetting cannot remove a file already downloaded.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Access denied | Confirm the key is valid, recreate the gateway and use the exact localhost origin. Twenty failed attempts in 30 seconds temporarily block login. |
| Stale transport | Check gateway logs and reconnect. Close unused tabs. Eight live connections are allowed per process, and browser connection limits can be lower. |
| Empty state | Wait for the relevant mechanism. Verify retention, optional models, feature gates and provider status. A new installation has no manufactured memories. |
| Gateway offline | Check Discord credentials and networking separately. When PostgreSQL and the application are running, retained history can still be read. |
| Timed out or large result | Narrow the date interval, select a field, or open a single record. Count and search operations can exceed the read timeout. |
| Old diagram lacks replay | Only instrumented runs retained in this process are replayable. Inspect the event journal, checkpoints and transitions for earlier evidence. |
| Removed records | Refresh tabs after erasure, especially if PostgreSQL notifications were unavailable. Segments, temporary observations and drawings have independent cleanup rules. |
| Unavailable settings | Configuration is read-only. Edit the source indicated, preserve JSON types and restart. Startup validation may reject invalid settings. Restore the previous files if necessary. |

The original `/health` and authenticated `POST /presence` contracts remain separate. Use the existing CLI for maintenance. See [architecture and coverage](observatory.md) and [verification](observatory-verification.md).
