import asyncio
from .observatory import runtime
import hashlib
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import corrections, decision, goals, mental_state, visual, voice_calls
from .contracts import Interpreter, Transport
from .db import enqueue, event, log, now
from .intentions import form_social, queue_discovery
from .knowledge import embedding_parts
from .knowledge import cognitive_recall, remember, terms
from .temporal import expectation
from .cognition import SHARE, decide, sharing
from .memory import consolidate, context
from .model_output import InvalidModelOutput
from .world import DAY, MINUTE


@dataclass(frozen=True)
class Eligibility:
    decision: str
    reason: str
    retry_at: datetime | None = None

    @property
    def blocking_conditions(self):
        return () if self.decision == "ALLOW" else (self.reason,)

    @property
    def temporary(self):
        return self.decision == "DEFER"


class DeliveryError(Exception):
    def __init__(self, kind, delay=0):
        self.kind, self.delay = kind, delay


@dataclass(frozen=True)
class AttachmentReceipt:
    message: str
    attachments: tuple[str, ...]


class Workers:
    def __init__(
        self, pool, engine, language: Interpreter, bridge: Transport, clock=now, *, voice_session=None
    ):
        self.pool, self.engine, self.language, self.bridge, self.clock = (
            pool,
            engine,
            language,
            bridge,
            clock,
        )
        self.world = engine.world
        self.experience = None
        self.voice_session = voice_session
        self.voice = None

    async def run(self, key, work, interval):
        while True:
            try:
                # Session lock covers external I/O. No open world transaction across network calls.
                async with self.pool.acquire() as c:
                    if await c.fetchval("SELECT pg_try_advisory_lock($1)", key):
                        try:
                            with runtime.observe(key, interval):
                                busy = await work(c)
                        finally:
                            await c.execute("SELECT pg_advisory_unlock($1)", key)
                    else:
                        busy = False
                await asyncio.sleep(0.05 if busy else interval)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log("worker.error", worker=key, error=type(e).__name__)
                await asyncio.sleep(min(10, interval + 1))

    async def inbox(self, c):
        at = self.clock()
        async with c.transaction():
            msg = await c.fetchrow(
                """SELECT i.* FROM inbound i WHERE i.state='pending' AND i.due <= $1
                AND (CASE WHEN $2::text IS NULL THEN i.id NOT LIKE 'voice:%'
                    ELSE i.id LIKE 'voice:' || $2 || ':%' END)
                AND NOT EXISTS(SELECT 1 FROM inbound p WHERE p.author=i.author AND p.channel=i.channel
                    AND p.state='pending' AND (p.at,p.id)<(i.at,i.id)
                    AND (CASE WHEN $2::text IS NULL THEN p.id NOT LIKE 'voice:%'
                        ELSE p.id LIKE 'voice:' || $2 || ':%' END))
                AND NOT EXISTS(SELECT 1 FROM commitment k WHERE k.status='active' AND k.ends>$1
                    AND (k.author,k.channel)<>(i.author,i.channel))
                ORDER BY i.at,i.id LIMIT 1""",
                at,
                self.voice_session,
            )
            if not msg:
                return False
            runtime.stage("receive")
            if not self.bridge.allowed(msg):
                await c.execute(
                    "UPDATE inbound SET state='expired',attachments='[]' WHERE id=$1",
                    msg["id"],
                )
                await event(
                    c,
                    at,
                    "discord.message.unauthorized",
                    msg["id"],
                    actor=msg["author"],
                )
                return True
            if (
                msg["at"] + timedelta(hours=self.world.cfg.get("max_latency_hours", 24))
                <= at
            ):
                await c.execute(
                    "UPDATE inbound SET state='expired' WHERE id=$1", msg["id"]
                )
                await event(
                    c, at, "discord.message.expired", msg["id"], actor=msg["author"]
                )
                return True
            activity = await self.engine.advance(c, at)
            if activity["kind"] in ("check", "session", "sleep"):
                await c.execute(
                    "UPDATE inbound SET due=$2 WHERE id=$1", msg["id"], activity["ends"]
                )
                return False
            parts = await c.fetch(
                """SELECT * FROM inbound WHERE author=$1 AND channel=$2 AND state='pending'
                AND (CASE WHEN $5::text IS NULL THEN id NOT LIKE 'voice:%' ELSE id=$6 END)
                AND at BETWEEN $3 AND $4 ORDER BY at,id LIMIT 8""",
                msg["author"],
                msg["channel"],
                msg["at"],
                msg["at"]
                + timedelta(seconds=self.world.cfg.get("debounce_seconds", 1.2)),
                self.voice_session,
                msg["id"],
            )
            batch = []
            length = 0
            for part in parts:
                if length + len(part["body"]) > 8000:
                    break
                batch.append(part)
                length += len(part["body"]) + 1
            msg = {
                **batch[-1],
                "parts": batch,
                "body": "\n".join(r["body"] for r in batch),
            }
            scope = msg["author"], msg["channel"]
            key = f"turn:{msg['id']}:{msg['deferrals']}"
            occurred = msg["at"]
            received = await c.fetchval(
                """SELECT id FROM event WHERE kind=$3 AND ref=$1
                AND actor=$2 ORDER BY id DESC LIMIT 1""",
                msg["id"],
                msg["author"],
                "voice.turn.received" if self.voice_session else "discord.message.received",
            )
            await mental_state.queue(
                c,
                key,
                "participant_message",
                received,
                occurred,
                at,
                scope,
                {"inbound": [part["id"] for part in batch]},
            )
            eid = await c.fetchval(
                "SELECT id FROM cognitive_event WHERE identity=$1", key
            )
            if not self.voice_session and self.world.cfg["proactive"] and expectation(msg["body"], occurred)[0] == "ACTIVE":
                await self.recall_discovery(c, msg, at)
            context_started = time.monotonic()
            runtime.stage("context")
            snapshot = await context(c, self.world, msg, at)
            if self.voice_session:
                log("voice.context", ref=msg["id"], elapsed_ms=round((time.monotonic() - context_started) * 1000))
            if not msg["guild"]:
                snapshot["voice_capability"] = (
                    "ongoing voice call" if self.voice_session else
                    "configured Discord voice" if self.voice else "unavailable"
                )
            if self.voice_session:
                snapshot.pop("visual_artifacts", None)
                snapshot["pending_intentions"] = []
                if getattr(self.bridge, "purpose", None):
                    snapshot["voice_call_context"] = self.bridge.purpose
            activity_id = activity["id"]
        ids = [r["id"] for r in batch]
        started = time.monotonic()
        try:
            if self.experience:
                observations = []
                for part in batch:
                    observations.extend(
                        await self.experience.perceive(c, part, snapshot)
                    )
                snapshot["observations"] = observations
            if (self.experience or self.voice_session) and self.world.cfg["retention"] and hasattr(self.language, "embed"):
                observations = snapshot["observations"]
                query = msg["body"] + " " + " ".join(
                    o.get("subjects", "") + " " + o.get("title", "") for o in observations
                )
                recall_started = time.monotonic()
                runtime.stage("recall")
                vector = await self.language.embed(query)
                if observations or vector:
                    snapshot.update(
                        await cognitive_recall(
                            c, msg["author"], msg["channel"], query, at,
                            self.world.cfg["memory_limit"], snapshot, vector,
                        )
                    )
                if self.voice_session:
                    log("voice.recall", ref=msg["id"], elapsed_ms=round((time.monotonic() - recall_started) * 1000))
            interpretation_started = time.monotonic()
            runtime.stage("interpret")
            proposal, facts = await self.language.interpret(snapshot, msg)
            if self.voice_session:
                log("voice.interpreted", ref=msg["id"], elapsed_ms=round((time.monotonic() - interpretation_started) * 1000))
            visual_plan = None
            if (
                self.world.cfg.get("visual_enabled") and self.world.cfg.get("visual_requested")
                and proposal["action"] == "none" and "visual" in proposal and not proposal.get("voice_request")
                and expectation(msg["body"], msg["at"])[0] not in ("WAITING_UNTIL_TIME", "WAITING_FOR_USER", "PAUSED")
            ):
                proposal["social"] = "REPLY"
                visual_plan = await visual.participant_plan(
                    c, self.world, self.language, getattr(self.experience, "public", None),
                    msg, snapshot, proposal["visual"], at,
                )
            speaking = (
                proposal["action"] == "none"
                and proposal.get("social") not in mental_state.SILENT
            )
            appraisal = mental_state.validate(
                proposal.get("cognition", {}),
                mental_state.memory_ids(snapshot),
                speaking=speaking and "cognition" in proposal,
            )
            selected = proposal.get("incorporate_intention") if speaking else None
            opportunities = {
                str(r["id"]): r
                for r in snapshot["pending_intentions"]
                if r["kind"]
                in (
                    "SHARE_DISCOVERY",
                    "SHARE_EXPERIENCE",
                    "INITIATE_CONVERSATION",
                    "RESUME_TOPIC",
                    "ASK_QUESTION",
                )
            }
            if (
                opportunities
                and "cognition" not in proposal
                and not proposal.get("unplanned")
                and not proposal.get("voice_request")
                and not visual_plan
                and proposal["action"] == "none"
                and snapshot["contact"]["outreach"]
                and self.world.cfg["optional_models"]
            ):
                try:
                    choice = await decision.select(
                        self.language,
                        opportunities,
                        {
                            "message": msg["body"],
                            "history": snapshot["history"],
                            "needs": snapshot["needs"],
                        },
                    )
                    selected = choice["selected_candidate"]
                except (ValueError, RuntimeError, TimeoutError):
                    pass
            vectors = (
                {topic: await self.language.embed(fact) for topic, fact, _ in facts}
                if self.experience and self.world.cfg["retention"]
                else {}
            )
        except Exception as e:
            n = msg["attempts"] + 1
            if isinstance(e, InvalidModelOutput) and n >= 2:
                async with c.transaction():
                    await enqueue(
                        c,
                        "reply:" + msg["id"],
                        msg,
                        "reply",
                        msg["id"],
                        at,
                        at + DAY,
                        "i lost the thread there. can you rephrase that?",
                    )
                    await c.execute(
                        "UPDATE inbound SET state='done',attempts=$2 WHERE id=ANY($1::text[])",
                        ids,
                        n,
                    )
                log("reply.clarification", ref=msg["id"])
                return True
            await c.execute(
                """UPDATE inbound SET attempts=$2,due=$3,state=$4 WHERE id=ANY($1::text[])""",
                ids,
                n,
                at
                + timedelta(
                    seconds=min(300, 2 ** min(n, 9))
                    if n < self.world.cfg["retry_limit"]
                    else 1800
                ),
                "pending",
            )
            log(
                "llm.interpret_failed", ref=msg["id"], error=type(e).__name__, attempt=n
            )
            return False
        at = self.clock()
        async with c.transaction():
            # Re-read after inference: deletion, calendar changes and time boundaries can intervene.
            activity = await self.engine.advance(c, at)
            if not await c.fetchval(
                "SELECT EXISTS(SELECT 1 FROM inbound WHERE id=$1 AND state='pending')",
                msg["id"],
            ):
                return True
            if self.world.activities[activity["kind"]][2] >= 80:
                return False
            if activity["id"] != activity_id:
                return True
            if activity["commitment"] and not await c.fetchval(
                """SELECT EXISTS(SELECT 1 FROM commitment
                WHERE id=$1 AND author=$2 AND channel=$3)""",
                activity["commitment"],
                msg["author"],
                msg["channel"],
            ):
                return False
            versions = snapshot["cognitive_version"]
            retain = self.world.cfg.get("retention", True)
            runtime.stage("validate")
            if not await mental_state.lock(c, versions, scope, at):
                return True
            selected_ids = appraisal["memory_ids"]
            if len(await mental_state.memories(c, selected_ids, scope)) != len(
                selected_ids
            ):
                return True
            social = proposal.get("social", "REPLY")
            wait = expectation(msg["body"], msg["at"])[0]
            if (
                wait in ("WAITING_UNTIL_TIME", "WAITING_FOR_USER", "PAUSED")
                and proposal["action"] == "none"
            ):
                social = "WAIT"
            if not await mental_state.commit(
                c,
                eid,
                "participant_message",
                scope,
                versions,
                appraisal,
                social,
                at,
                occurred,
                retain=retain,
            ):
                return True
            if (
                not activity["commitment"]
                and proposal["action"] == "none"
                and social
                in ("REPLY", "ASK_QUESTION", "RESUME_TOPIC", "SHARE_DISCOVERY")
            ):
                await c.execute(
                    "UPDATE world SET chat_until=$1 WHERE id=1",
                    at + MINUTE * self.world.cfg["conversation_minutes"],
                )
                await self.engine.advance(c, at)
            runtime.stage("integrate")
            result = await self.engine.action(c, msg, proposal, at)
            if self.world.cfg.get("retention", True):
                await consolidate(c, msg, facts)
                for topic, embedding in vectors.items():
                    if embedding:
                        values, space = embedding_parts(embedding)
                        await c.execute(
                            "UPDATE memory SET embedding=$1,embedding_space=$4 WHERE source=ANY($2::text[]) AND topic=$3",
                            values,
                            ids,
                            topic,
                            space,
                        )
                for part in batch:
                    observations = await c.fetchval(
                        "SELECT observations FROM inbound WHERE id=$1", part["id"]
                    )
                    for o in observations:
                        visible_image = o["type"] == "image" and o.get("confidence", 0) >= 0.6
                        significant = visible_image and (
                            facts
                            or any(
                                s in part["body"].lower()
                                for s in (
                                    "my ",
                                    "i drew",
                                    "i made",
                                    "i painted",
                                    "remember",
                                    "artwork",
                                )
                            )
                        )
                        shared = (
                            o["type"] in ("article", "youtube")
                            and o["coverage"] not in ("unavailable", "metadata only")
                            and o.get("note", {}).get("claim")
                        )
                        if significant or shared:
                            origin = await event(
                                c,
                                at,
                                "perception.remembered",
                                part["id"],
                                actor=msg["author"],
                            )
                            fact = (
                                (
                                    o["subjects"]
                                    + " "
                                    + o["objects"]
                                    + " "
                                    + o["ambiguity"]
                                )
                                if visible_image
                                else o["note"]["claim"]
                            )
                            await remember(
                                c,
                                key=part["id"] + ":" + o["id"],
                                kind=o["type"],
                                origin=origin,
                                at=part["at"],
                                topic=(
                                    ("artwork " if significant else o["type"] + " ")
                                    + o["id"]
                                ),
                                fact=fact + " | participant: " + part["body"][:300],
                                importance=0.72,
                                confidence=o.get("confidence", 0.65),
                                source=part["id"],
                                author=msg["author"],
                                channel=msg["channel"],
                            )
            if social == "END_CONVERSATION" or (social == "WAIT" and wait == "ACTIVE"):
                await c.execute(
                    "UPDATE conversation_thread SET state=$2 WHERE source=$1",
                    msg["id"],
                    "CLOSED" if social == "END_CONVERSATION" else "WAITING_FOR_USER",
                )
            origin = await event(
                c,
                at,
                "social.decision",
                msg["id"],
                actor=msg["author"],
                decision=social,
                action=proposal["action"],
            )
            voice_result = None
            if not msg["guild"] and proposal.get("voice_request"):
                voice_result = (await self.voice.request(c, msg, proposal, snapshot, origin, at)
                                if self.voice else "VOICE_UNAVAILABLE")
                result = voice_calls.REQUEST_STATUS[voice_result]
            if facts and self.world.cfg["retention"]:
                await c.execute(
                    """INSERT INTO experience(identity,origin,kind,occurred_at,author,channel,facts,outcome,significance,evidence_refs,processed_at)
                    VALUES($1,$2,'conversation',$3,$4,$5,$6,$7,$8,ARRAY[$2::bigint],$3) ON CONFLICT(identity) DO NOTHING""",
                    "conversation:" + msg["id"],
                    origin,
                    at,
                    msg["author"],
                    msg["channel"],
                    {"statements": [f[1] for f in facts]},
                    {"topics": [f[0] for f in facts]},
                    max(f[2] for f in facts),
                )
            recalled = snapshot["reported_facts"]
            await c.execute(
                """INSERT INTO decision_trace(at,origin,version,selected,reason,model,refs,candidates,
                activity,relevance,runtime_ms,outcome) SELECT $1,$2,version,$3,$4,$5,$6,$7,current_activity,$8,$9,$10 FROM world""",
                at,
                origin,
                social,
                proposal["action"],
                getattr(self.language, "used_models", {}).get(
                    "interpretation", getattr(self.language, "model", None)
                ),
                [m["id"] for m in recalled],
                [
                    "REPLY",
                    "ACKNOWLEDGE",
                    "DEFER",
                    "WAIT",
                    "DECLINE",
                    "END_CONVERSATION",
                    "NO_ACTION",
                ],
                sum(m["relevance"] for m in recalled) / len(recalled)
                if recalled
                else None,
                int((time.monotonic() - started) * 1000),
                "private" if social in ("WAIT", "DEFER", "NO_ACTION") else "queued",
            )
            if (
                social in ("DEFER", "WAIT", "NO_ACTION")
                and proposal["action"] == "none" and not voice_result
            ):
                if social == "DEFER" and not self.voice_session:
                    due = at + 15 * MINUTE
                    expires = occurred + timedelta(hours=self.world.cfg["max_latency_hours"])
                    if due < expires:
                        motivation = appraisal.get("motivation") or "Return to the participant's unresolved message."
                        iid = await form_social(
                            c, origin, "DEFER_RESPONSE", msg, at,
                            (expires - at).total_seconds() / 3600, 0.5, motivation,
                            {"message": msg["id"], "reason": motivation,
                             "reconsideration": "available activity and conversation",
                             "response_needed": True},
                        )
                        key = "reply:" + msg["id"]
                        await enqueue(c, key, msg, "reply", msg["id"], due, expires)
                        await c.execute(
                            """UPDATE outbox SET origin=$2,intention_id=$3,decision='DEFER_RESPONSE',
                            cognition_id=$4,error='response_deferred',evaluated_at=$5,state='pending' WHERE id=$1""",
                            key, origin, iid, eid if appraisal.get("points") else None, at,
                        )
                await c.execute(
                    "UPDATE inbound SET state='done',burst=$2,attachments='[]' WHERE id=ANY($1::text[])",
                    ids,
                    msg["id"],
                )
                return True
            await enqueue(
                c, "reply:" + msg["id"], msg, "reply", msg["id"], at, at + DAY, result
            )
            await c.execute(
                "UPDATE outbox SET origin=$2 WHERE id=$1", "reply:" + msg["id"], origin
            )
            await c.execute(
                "UPDATE outbox SET decision=$2,cognition_id=$3 WHERE id=$1",
                "reply:" + msg["id"],
                voice_result or social,
                eid if appraisal.get("points") and not voice_result else None,
            )
            if visual_plan:
                await visual.commit_participant(
                    c, self.world.cfg, msg, origin, "reply:" + msg["id"], visual_plan, at
                )
            if (
                not visual_plan and not voice_result and not self.voice_session
                and selected
                and social not in mental_state.SILENT
                and result is None
                and await c.fetchval("SELECT pg_try_advisory_xact_lock(797004)")
            ):
                iid = int(selected)
                moved = await c.fetchval(
                    """UPDATE outbox o SET state='expired',intention_id=NULL,error='incorporated'
                    FROM intention i WHERE i.id=$1 AND o.intention_id=i.id AND o.state='pending'
                    AND i.status IN ('PENDING','DEFERRED') AND i.author=$2 AND i.channel=$3 AND i.expires_at>$4
                    AND i.kind<>'SHARE_ARTIFACT'
                    AND NOT EXISTS(SELECT FROM preference WHERE author=$2 AND NOT outreach)
                    RETURNING i.id""",
                    iid,
                    msg["author"],
                    msg["channel"],
                    at,
                )
                if moved:
                    await c.execute(
                        """UPDATE outbox SET intention_id=$2,continuation_url=CASE WHEN $3 THEN (
                        SELECT m.url FROM intention i JOIN media_item m ON m.key=i.payload->>'item'
                        WHERE i.id=$2 AND i.kind='SHARE_DISCOVERY') END WHERE id=$1""",
                        "reply:" + msg["id"],
                        iid,
                        proposal.get("separate_source_link", False),
                    )
            await c.execute(
                "UPDATE inbound SET state='done',result=$2,burst=$3,attachments='[]' WHERE id=ANY($1::text[])",
                ids,
                result,
                msg["id"],
            )
            await c.execute(
                """UPDATE outbox SET state='expired',error='turn_not_selected',evaluated_at=$2
                WHERE id LIKE 'recall:%:' || $1 AND state='pending'""",
                msg["id"], at,
            )
        return True

    async def recall_discovery(self, c, msg, at):
        if msg["guild"] is not None or not await c.fetchval(
            """SELECT coalesce((SELECT outreach FROM preference WHERE author=$1), true)
            AND NOT EXISTS(SELECT FROM conversation_thread WHERE author=$1 AND channel=$2
                           AND (state='PAUSED' OR expectation='participant requested space'))""",
            msg["author"], msg["channel"],
        ):
            return
        words = terms(msg["body"])
        if len(words) < 2:
            return
        rows = await c.fetch(
            """SELECT m.experience_id,m.subject,m.strength,m.salience,m.last_reinforced_at,x.facts->>'title' AS title
            FROM discovery_motivation m JOIN experience x ON x.id=m.experience_id
            WHERE last_reinforced_at BETWEEN $1::timestamptz - interval '7 days' AND $1
            AND NOT EXISTS(SELECT FROM intention i WHERE i.kind='SHARE_DISCOVERY'
                AND i.author=$2 AND i.channel=$3 AND i.payload->>'item'=x.facts->>'item'
                AND NOT (i.status IN ('EXPIRED','CANCELLED') AND i.last_reason IN ('expired','turn_not_selected','newer_turn')))
            ORDER BY m.last_reinforced_at DESC,m.experience_id DESC LIMIT 24""",
            at, msg["author"], msg["channel"],
        )
        candidates = []
        for record in rows:
            matches = words & terms(record["subject"] + " " + record["title"])
            elapsed = (at - record["last_reinforced_at"]).total_seconds() / 3600
            salience = record["salience"] * 2 ** (-elapsed / 72)
            if len(matches) >= 2 and salience >= 0.1:
                candidates.append((min(1, (record["strength"] + salience) / 2), record["experience_id"]))
        if candidates:
            priority, experience_id = max(candidates)
            await queue_discovery(c, self.world, experience_id, msg, at, priority, reply_only=True)

    async def eligible(self, c, row, at):
        if not self.bridge.allowed(row):
            return Eligibility("CANCEL", "unauthorized")
        if self.voice_session and hasattr(self.bridge, "active") and not await self.bridge.active(c):
            return Eligibility("CANCEL", "voice_session_ended")
        if row["reason"] == "webhook":
            return Eligibility("ALLOW", "authorized")
        if row["decision"] == "CORRECT_BELIEF" and not await corrections.pending(c, row["intention_id"]):
            return Eligibility("CANCEL", "belief_changed")
        if row["decision"] == "SHARE_ARTIFACT" and (
            not self.world.cfg.get("visual_enabled") or not self.world.cfg.get("visual_sharing")
            or not row["visual_revision_id"]
        ):
            return Eligibility("CANCEL", "drawing_unavailable")
        if (
            row["intention_id"]
            and hasattr(self.bridge, "is_ready")
            and not self.bridge.is_ready()
        ):
            return Eligibility("DEFER", "transport_disconnected")
        activity = await c.fetchrow("SELECT * FROM activity WHERE status='active'")
        if not activity or activity["ends"] <= at:
            return Eligibility("DEFER", "world_transition")
        if row["reason"] == "voice_opening":
            if await voice_calls.available(c, self.world, (row["author"], row["channel"]), at):
                return Eligibility("ALLOW", "authorized")
            return Eligibility("CANCEL", "activity_restriction")
        if row["reason"] == "reply":
            if row["decision"] in ("DEFER_RESPONSE", "SOURCE_CONTINUATION") and row["state"] == "pending":
                thread = await c.fetchrow(
                    "SELECT state,until_at,expectation FROM conversation_thread WHERE author=$1 AND channel=$2",
                    row["author"], row["channel"],
                )
                if thread and (thread["state"] == "PAUSED" or thread["expectation"] == "participant requested space"):
                    return Eligibility("DEFER", "participant_space", thread["until_at"])
                if await c.fetchval(
                    """SELECT EXISTS(SELECT FROM inbound i JOIN inbound old ON old.id=$3
                    WHERE i.author=$1 AND i.channel=$2 AND (i.at,i.id)>(old.at,old.id)
                    AND i.burst IS DISTINCT FROM old.id)""",
                    row["author"], row["channel"], row["ref"],
                ):
                    return Eligibility("CANCEL", "newer_turn")
            if (
                row["cognition_id"]
                and row["state"] == "pending"
                and not await mental_state.decision(
                    c, row["cognition_id"], (row["author"], row["channel"])
                )
            ):
                return Eligibility("CANCEL", "missing_evidence")
            booked = await c.fetchrow(
                "SELECT starts,status FROM commitment WHERE id=$1", row["ref"]
            )
            if booked and (
                booked["status"] not in ("confirmed", "clarify")
                or (booked["starts"] and booked["starts"] <= at)
            ):
                return Eligibility("CANCEL", "commitment_changed")
        if row["reason"] == "checkin":
            live = await c.fetchval(
                """SELECT EXISTS(SELECT 1 FROM checkin x JOIN memory m ON m.id=x.memory_id
                WHERE x.intent=$1 AND NOT m.superseded AND NOT EXISTS(SELECT 1 FROM inbound i
                WHERE i.author=x.author AND i.at>=x.evaluated AND $2::bigint IS NULL))""",
                row["id"],
                row["intention_id"],
            )
            if not live:
                return Eligibility("CANCEL", "checkin_stale")
        if row["reason"] != "reply":
            destinations = getattr(self.bridge, "proactive_channels", set())
            if destinations and row["channel"] not in destinations:
                return Eligibility("CANCEL", "invalid_destination")
            pref = await c.fetchrow(
                "SELECT * FROM preference WHERE author=$1", row["author"]
            )
            if not self.world.cfg["proactive"] or (pref and not pref["outreach"]):
                return Eligibility("CANCEL", "outreach_disabled")
            hours = (
                [pref["quiet_start"], pref["quiet_end"]]
                if pref
                else self.world.cfg["quiet_hours"]
            )
            if self.world.quiet(at, hours):
                retry = at.replace(second=0, microsecond=0)
                while self.world.quiet(retry, hours):
                    retry += timedelta(minutes=1)
                return Eligibility("DEFER", "quiet_hours", retry)
            if row["reason"] in (
                "study",
                "checkin",
                "discovery",
                "experience",
                "social",
            ):
                thread = await c.fetchrow(
                    "SELECT state,until_at,last_user FROM conversation_thread WHERE author=$1 AND channel=$2",
                    row["author"],
                    row["channel"],
                )
                if (
                    thread
                    and (
                        thread["state"]
                        in ("WAITING_UNTIL_TIME", "WAITING_FOR_USER", "PAUSED")
                        or not row["intention_id"]
                        and row["evaluated"]
                        and thread["last_user"] > row["evaluated"]
                    )
                ) or activity["kind"] == "talk":
                    return Eligibility(
                        "DEFER" if row["intention_id"] else "CANCEL",
                        "thread_busy",
                        activity["ends"]
                        if activity["kind"] == "talk"
                        else thread["until_at"],
                    )
                if await c.fetchval(
                    "SELECT EXISTS(SELECT FROM inbound WHERE state='pending' AND author=$1)",
                    row["author"],
                ):
                    return Eligibility(
                        "DEFER" if row["intention_id"] else "CANCEL", "pending_inbound"
                    )
                if row["reason"] in (
                    "checkin",
                    "discovery",
                    "experience",
                    "social",
                ) and activity["kind"] not in ("read", "rest"):
                    return Eligibility(
                        "DEFER" if row["intention_id"] else "CANCEL",
                        "activity_restriction",
                        activity["ends"],
                    )
                start = self.world.day(at.astimezone(self.world.zone).date())[0].start
                recent = await c.fetchrow(
                    """SELECT count(*) FILTER(WHERE coalesce(sent_at,first_send)>=$2) AS today,
                    max(coalesce(sent_at,first_send)) AS latest,max(coalesce(sent_at,first_send)) FILTER(WHERE topic=$3) AS same_topic
                    FROM outbox WHERE author=$1 AND reason IN ('study','checkin','discovery','experience','social')
                    AND state IN ('sent','uncertain','sending') AND id!=$4""",
                    row["author"],
                    start,
                    row["topic"],
                    row["id"],
                )
                limits = []
                if recent["today"] >= self.world.cfg["proactive_daily"]:
                    limits.append(
                        self.world.day(at.astimezone(self.world.zone).date() + DAY)[
                            0
                        ].start
                    )
                for field, setting in (
                    ("latest", "proactive_cooldown_hours"),
                    ("same_topic", "topic_cooldown_hours"),
                ):
                    if recent[field]:
                        limits.append(
                            recent[field] + timedelta(hours=self.world.cfg[setting])
                        )
                if limits and max(limits) > at:
                    return Eligibility(
                        "DEFER" if row["intention_id"] else "CANCEL",
                        "cooldown",
                        max(limits),
                    )
                ignored = await c.fetchval(
                    """SELECT count(*)=2 AND bool_and(NOT answered) FROM (
                    SELECT EXISTS(SELECT FROM inbound i WHERE i.author=o.author AND i.channel=o.channel
                    AND i.at BETWEEN o.sent_at AND o.sent_at+interval '24 hours') AS answered
                    FROM outbox o WHERE o.author=$1 AND o.channel=$2 AND o.reason IN ('discovery','study','checkin','experience','social')
                    AND o.state='sent' AND o.sent_at BETWEEN $3 AND $4 ORDER BY o.sent_at DESC LIMIT 2) history""",
                    row["author"],
                    row["channel"],
                    at - 30 * DAY,
                    at - DAY,
                )
                if ignored:
                    return Eligibility(
                        "DEFER" if row["intention_id"] else "CANCEL",
                        "unanswered_outreach",
                    )
            if row["reason"] in ("arrival", "followup"):
                if activity["commitment"] != row["ref"] or activity["kind"] not in (
                    "talk",
                    "waiting",
                ):
                    return Eligibility("CANCEL", "commitment_changed")
        if activity["kind"] in ("check", "sleep", "session"):
            return Eligibility("DEFER", "activity_restriction", activity["ends"])
        if activity["commitment"]:
            party = await c.fetchrow(
                "SELECT author,channel FROM commitment WHERE id=$1",
                activity["commitment"],
            )
            if party and any(party[k] != row[k] for k in ("author", "channel")):
                return Eligibility("DEFER", "conflicting_appointment", activity["ends"])
        return Eligibility("ALLOW", "authorized")

    async def outbox(self, c):
        if not await c.fetchval("SELECT pg_try_advisory_lock(797004)"):
            return False
        try:
            return await self.dispatch(c)
        finally:
            await c.execute("SELECT pg_advisory_unlock(797004)")

    async def dispatch(self, c):
        at = self.clock()
        await c.execute(
            """UPDATE outbox SET state=CASE WHEN state='sending' THEN 'uncertain' ELSE 'expired' END
            ,error=CASE WHEN state='sending' THEN 'acknowledgment_unknown' ELSE 'expired' END, evaluated_at=$1
            WHERE state IN ('pending','sending') AND expires <= $1""",
            at,
        )
        row = await c.fetchrow(
            """SELECT o.* FROM outbox o LEFT JOIN intention intent ON intent.id=o.intention_id WHERE state IN ('pending','sending') AND due <= $1
            AND (CASE WHEN $2::text IS NULL THEN ref NOT LIKE 'voice:%'
                ELSE reason IN ('reply','voice_opening') AND ref LIKE 'voice:' || $2 || ':%' END)
            AND (reason!='reply' OR NOT EXISTS(SELECT 1 FROM outbox prior JOIN inbound p ON p.id=prior.ref
            JOIN inbound i ON i.id=o.ref WHERE prior.reason='reply' AND prior.channel=o.channel
            AND prior.state IN ('pending','sending') AND (p.at,p.id)<(i.at,i.id)
            AND (CASE WHEN $2::text IS NULL THEN p.id NOT LIKE 'voice:%'
                ELSE p.id LIKE 'voice:' || $2 || ':%' END)))
            ORDER BY CASE reason WHEN 'reply' THEN 0 WHEN 'arrival' THEN 1 WHEN 'followup' THEN 1 ELSE 2 END,intent.priority DESC NULLS LAST,due,o.id LIMIT 1""",
            at,
            self.voice_session,
        )
        if not row:
            return False
        runtime.stage("eligibility")
        if (
            row["first_send"]
            and at - row["first_send"] > timedelta(seconds=90)
            and row["state"] == "sending"
        ):
            await c.execute(
                "UPDATE outbox SET state='uncertain',error='delivery acknowledgement lost' WHERE id=$1",
                row["id"],
            )
            return True
        try:
            decision = await self.eligible(c, row, at)
            if decision.decision != "ALLOW":
                await self.defer(c, row, decision, at)
                return True
            invitation = None
            if not self.voice_session and row["intention_id"]:
                invitation = await c.fetchrow("SELECT * FROM voice_call WHERE invitation=$1", row["id"])
                if invitation and (
                    invitation["state"] != "invited" or invitation["expires_at"] <= at
                    or not self.voice or not self.voice.can_invite(row, invitation["destination"])
                ):
                    pending = (
                        invitation["state"] == "invited" and invitation["expires_at"] > at
                        and self.voice and getattr(self.voice, "status", None) == "initializing"
                    )
                    await self.defer(c, row, Eligibility(
                        "DEFER" if pending else "CANCEL", "voice_invitation_unavailable"
                    ), at)
                    return True
            body = row["body"]
            attachment_context = None
            if row["visual_revision_id"]:
                outcome, attachment = await visual.delivery(c, self.world.cfg, row)
                if outcome == "waiting":
                    await self.defer(c, row, Eligibility(
                        "DEFER", "awaiting_visual", max(at + timedelta(seconds=5), attachment)
                    ), at)
                    return True
                if outcome == "ready":
                    files, attachment_context = attachment
                    row = {**row, "delivery_attachments": files}
                elif row["reason"] != "reply" or row["state"] != "pending" or row["first_send"] or outcome == "forbidden":
                    await self.defer(c, row, Eligibility("CANCEL", "drawing_unavailable"), at)
                    return True
                else:
                    body = {
                        "disabled": "drawing is disabled here.",
                        "too_large": "i saved the drawing, but it's too large to attach.",
                    }.get(outcome, {
                        "renderer_unavailable": "the drawing renderer isn't reachable right now.",
                        "renderer_busy": "the drawing renderer is busy. try again in a bit.",
                        "renderer_rejected_specification": "the renderer couldn't accept that drawing's geometry or size.",
                        "renderer_resource_limit": "the drawing exceeded the renderer's size or complexity limit.",
                        "render_timeout": "the drawing renderer ran out of time.",
                        "job_expired": "the drawing didn't finish before its render job expired.",
                    }.get(attachment, "i couldn't render that drawing."))
                    await c.execute(
                        """UPDATE outbox SET body=$2,visual_revision_id=NULL,grounded_activity=NULL
                        WHERE id=$1 AND state='pending'""", row["id"], body,
                    )
            activity_id = await c.fetchval("SELECT current_activity FROM world")
            if (
                row["grounded_activity"]
                and activity_id != row["grounded_activity"]
                and row["state"] == "pending"
            ):
                body = None
            if not body:
                msg = await c.fetchrow("SELECT * FROM inbound WHERE id=$1", row["ref"])
                snapshot = await context(
                    c,
                    self.world,
                    msg if row["reason"] == "reply" else row,
                    at,
                    row["ref"],
                )
                snapshot["selected_action"] = row["decision"] or row["reason"]
                if (row["decision"] or "").startswith("VOICE_"):
                    snapshot["voice_request_result"] = row["decision"].removeprefix("VOICE_").lower()
                if row["reason"] == "voice_opening":
                    snapshot["voice_opening"] = self.bridge.purpose
                elif self.voice_session and getattr(self.bridge, "purpose", None):
                    snapshot["voice_call_context"] = self.bridge.purpose
                if attachment_context:
                    snapshot["visual_delivery"] = attachment_context
                if row["cognition_id"]:
                    spoken = await mental_state.decision(
                        c, row["cognition_id"], (row["author"], row["channel"])
                    )
                    if not spoken:
                        await self.defer(
                            c, row, Eligibility("CANCEL", "missing_evidence"), at
                        )
                        return True
                    snapshot["communicative_decision"] = spoken
                    for key in (
                        "reported_facts",
                        "beliefs_and_opinions",
                        "participant_impressions",
                        "structural_analogies",
                        "active_memories",
                        "relational_state",
                        "episodic_memory",
                    ):
                        snapshot.pop(key, None)
                if row["reason"] == "reply":
                    parts = await c.fetch(
                        "SELECT body,observations FROM inbound WHERE burst=$1 ORDER BY at,id",
                        msg["id"],
                    )
                    snapshot["latest"] = (
                        "\n".join(p["body"] for p in parts) or msg["body"]
                    )
                    snapshot["observations"] = [
                        o for p in parts for o in p["observations"]
                    ] or msg["observations"]
                elif row["reason"] == "experience" and not row["intention_id"]:
                    snapshot["selected_experience"] = dict(
                        await c.fetchrow(
                            "SELECT kind,facts,outcome,interpretation,reaction FROM experience WHERE id=$1 AND author IS NULL",
                            int(row["ref"]),
                        )
                    )
                elif row["reason"] == "discovery" and not row["intention_id"]:
                    found = await c.fetchrow(
                        """SELECT m.title,m.url,j.checkpoint FROM media_item m JOIN event e ON e.ref=m.key
                        JOIN event j ON j.id=e.cause WHERE e.id=$1""",
                        row["origin"],
                    )
                    if not found:
                        await self.defer(c, row, Eligibility("CANCEL", "abandoned"), at)
                        return True
                    snapshot["discovery"] = dict(found)
                elif row["reason"] == "checkin":
                    fact = await c.fetchval(
                        "SELECT fact FROM memory WHERE id=$1", int(row["ref"])
                    )
                    snapshot["reason_detail"] = {
                        "source": fact,
                        "instruction": "Ask briefly about this specific open topic. Do not assume an outcome or ask about other topics.",
                    }
                elif row["reason"] == "study":
                    study = await c.fetchrow(
                        "SELECT kind,starts,ends,status FROM activity WHERE id=$1",
                        int(row["ref"]),
                    )
                    snapshot["reason_detail"] = {
                        "completed_assessment": dict(study),
                        "instruction": "Share a brief observation only about the recorded assessment. Avoid inventing its contents.",
                    }
                if row["intention_id"]:
                    intended = await c.fetchrow(
                        "SELECT kind,motivation,payload FROM intention WHERE id=$1",
                        row["intention_id"],
                    )
                    snapshot["selected_intention"] = dict(intended)
                    if intended["kind"] == "ASK_QUESTION":
                        snapshot["question_source"] = await c.fetchval(
                            "SELECT fact FROM memory WHERE id=$1 AND author=$2 AND channel=$3 AND NOT superseded",
                            intended["payload"]["memory"],
                            row["author"],
                            row["channel"],
                        )
                    if intended["kind"] in (
                        "SHARE_EXPERIENCE",
                        "INITIATE_CONVERSATION",
                        "RESUME_TOPIC",
                    ):
                        snapshot["selected_experience"] = dict(
                            await c.fetchrow(
                                "SELECT kind,facts,outcome,interpretation,reaction FROM experience WHERE id=$1 AND author IS NULL",
                                intended["payload"]["experience"],
                            )
                        )
                    if intended["kind"] == "SHARE_DISCOVERY":
                        item = await c.fetchrow(
                            "SELECT title,url FROM media_item WHERE key=$1 AND examined IS NOT NULL",
                            intended["payload"]["item"],
                        )
                        if not item:
                            await self.defer(
                                c, row, Eligibility("CANCEL", "missing_evidence"), at
                            )
                            return True
                        snapshot["discovery"] = {
                            **item,
                            "checkpoint": intended["payload"],
                        }
                        snapshot["observations"] = [
                            *snapshot.get("observations", []),
                            {"type": "discovery", **intended["payload"]},
                        ]
                if (
                    self.experience
                    and row["reason"] in ("study", "checkin")
                    and not row["decision"]
                ):
                    judgment = await decide(
                        self.language,
                        "discovery",
                        SHARE,
                        {**snapshot, "eligible": True},
                        sharing,
                    )
                    await c.execute(
                        "UPDATE outbox SET decision=$2 WHERE id=$1",
                        row["id"],
                        judgment["action"],
                    )
                    if judgment["action"] != "SHARE":
                        await self.defer(c, row, Eligibility("CANCEL", "abandoned"), at)
                        return True
                elif row["reason"] in ("study", "checkin") and row["decision"] not in (
                    None,
                    "SHARE",
                ):
                    await self.defer(c, row, Eligibility("CANCEL", "abandoned"), at)
                    return True
                if self.voice_session:
                    snapshot["medium"] = "live voice"
                elif not invitation and not row["first_send"]:
                    invitation = await voice_calls.invite(c, self.voice, self.language, row, snapshot, at)
                if invitation:
                    snapshot["voice_invitation"] = True
                try:
                    render_started = time.monotonic()
                    runtime.stage("wording")
                    body = await self.language.render(snapshot, row["reason"])
                    if self.voice_session:
                        log("voice.wording", ref=row["ref"], elapsed_ms=round((time.monotonic() - render_started) * 1000))
                    if invitation and "://" in body:
                        raise ValueError("voice invitation wording supplied an unexpected URL")
                except ValueError:
                    if attachment_context and row["reason"] == "reply":
                        body = (
                            "here's my reconstruction. some details may differ."
                            if any("Reconstruction from" in text for text in attachment_context["uncertainty"])
                            else f"here's version {attachment_context['number']} of the drawing."
                        )
                    elif (
                        row["reason"] != "reply"
                        or row["intention_id"]
                        or row["cognition_id"]
                        or row["attempts"] < 1
                    ):
                        raise
                    else:
                        body = "i lost the thread there. can you rephrase that?"
                        log("reply.clarification", ref=row["id"])
                if row["continuation_url"] and row["continuation_url"] in body:
                    text = body.replace(row["continuation_url"], "").strip(" <>\n")
                    if text:
                        body = text
                    else:
                        await c.execute("UPDATE outbox SET continuation_url=NULL WHERE id=$1", row["id"])
                        row = {**row, "continuation_url": None}
                if attachment_context and any(
                    "Reconstruction from" in text for text in attachment_context["uncertainty"]
                ) and "reconstruct" not in body.lower():
                    body = ("i reconstructed this from the image, so some details may differ. " + body)[:1800]
                await c.execute(
                    "UPDATE outbox SET body=$2,grounded_activity=$3 WHERE id=$1",
                    row["id"],
                    body,
                    activity_id,
                )
                if activity_id != await c.fetchval(
                    "SELECT current_activity FROM world"
                ):
                    return True
            at = self.clock()
            decision = await self.eligible(c, row, at)
            if decision.decision != "ALLOW" or at >= row["expires"]:
                await self.defer(
                    c,
                    row,
                    Eligibility("CANCEL", "expired")
                    if at >= row["expires"]
                    else decision,
                    at,
                )
                return True
            async with c.transaction():
                await c.execute("SELECT id FROM world WHERE id=1 FOR UPDATE")
                decision = await self.eligible(c, row, at)
                if decision.decision != "ALLOW":
                    await self.defer(c, row, decision, at)
                    return True
                if invitation and not await c.fetchval(
                    "SELECT EXISTS(SELECT FROM voice_call WHERE id=$1 AND state='invited' AND expires_at>$2)",
                    invitation["id"], at,
                ):
                    await self.defer(c, row, Eligibility("CANCEL", "voice_invitation_expired"), at)
                    return True
                if (row["decision"] or "").startswith("VOICE_"):
                    body = await c.fetchval("SELECT body FROM outbox WHERE id=$1 FOR UPDATE", row["id"]) or body
                exists = await c.fetchval(
                    """UPDATE outbox SET state='sending',evaluated_at=$2,error=NULL,first_send=coalesce(first_send,$2)
                    WHERE id=$1 AND state IN ('pending','sending') RETURNING id""",
                    row["id"],
                    at,
                )
            if not exists:
                return True
            nonce = str(
                int.from_bytes(hashlib.sha256(row["id"].encode()).digest()[:8], "big")
            )
            if invitation:
                body = body + "\n\n" + invitation["destination"]
            if self.voice_session and hasattr(self.bridge, "spoken"):
                body = self.bridge.spoken(body)
            runtime.stage("deliver", waiting=True)
            receipt = await self.bridge.deliver(row, body, nonce)
            runtime.stage("receipt")
            attachment_ids = ()
            if isinstance(receipt, AttachmentReceipt):
                attachment_ids = receipt.attachments
                receipt = receipt.message
            async with c.transaction():
                continuation = row["continuation_url"]
                await c.execute(
                    """UPDATE outbox SET state='sent',receipt=$2,sent_at=$3,error=NULL,body=$6,
                    intention_id=CASE WHEN $4 THEN NULL ELSE intention_id END,attachment_receipts=$5 WHERE id=$1""",
                    row["id"],
                    receipt,
                    self.clock(),
                    bool(continuation),
                    list(attachment_ids),
                    body,
                )
                if invitation:
                    await voice_calls.transition(c, invitation, "waiting", "invitation_delivered", self.clock())
                if continuation:
                    key = row["id"] + ":source"
                    await enqueue(c, key, row, "reply", row["ref"], self.clock(), row["expires"], continuation)
                    await c.execute(
                        """UPDATE outbox SET origin=$2,intention_id=$3,decision='SOURCE_CONTINUATION',
                        state='pending',evaluated_at=$4 WHERE id=$1""",
                        key, row["origin"], row["intention_id"], self.clock(),
                    )
                if row["reason"] != "webhook":
                    await corrections.capture(c, row, body, self.clock())
                    delivered = await event(
                        c,
                        self.clock(),
                        "voice.turn.played" if self.voice_session else "discord.message.sent",
                        row["ref"],
                        actor=row["author"],
                        parent_id=row["origin"],
                        reason=row["reason"],
                        **({"visual_revision": row["visual_revision_id"],
                            "attachments": list(attachment_ids)} if attachment_ids else {}),
                    )
                    if row["intention_id"] and not continuation:
                        goal_id = await c.fetchval(
                            "SELECT goal_id FROM intention WHERE id=$1",
                            row["intention_id"],
                        )
                        if goal_id:
                            await goals.progress(
                                c, goal_id, delivered, self.clock(), complete=True
                            )
                    await c.execute(
                        """UPDATE conversation_thread SET last_reply=$3,
                        unresolved=CASE WHEN $4::text LIKE '%?' THEN right($4,450) ELSE unresolved END
                        WHERE author=$1 AND channel=$2""",
                        row["author"],
                        row["channel"],
                        self.clock(),
                        body,
                    )
                    if not continuation:
                        await c.execute(
                            "UPDATE decision_trace SET outcome='delivered',eligibility='ALLOW',blocks='{}',retry_at=NULL WHERE origin=$1 OR intention_id=$2",
                            row["origin"],
                            row["intention_id"],
                        )
            log("delivery.sent", ref=row["id"])
        except Exception as e:
            n = row["attempts"] + 1
            kind = e.kind if isinstance(e, DeliveryError) else type(e).__name__
            if kind == "attachment_rejected" and not row["first_send"]:
                await c.execute(
                    """UPDATE outbox SET state='pending',attempts=$2,due=$3,error=$4,
                    evaluated_at=$3,first_send=NULL,visual_revision_id=NULL,grounded_activity=NULL,
                    body='i saved the drawing, but discord rejected the attachment.'
                    WHERE id=$1 AND state='sending'""",
                    row["id"], n, at, kind,
                )
                log("delivery.attachment_rejected", ref=row["id"])
                return True
            if self.voice_session and kind == "voice_interrupted":
                await c.execute(
                    """UPDATE outbox SET state='uncertain',error=$2,evaluated_at=$3 WHERE id=$1""",
                    row["id"], kind, at,
                )
                return True
            delay = max(min(300, 2 ** min(n, 8)), getattr(e, "delay", 0))
            # A definite 429 never created a message. A timeout may have created one.
            state = await c.fetchval("SELECT state FROM outbox WHERE id=$1", row["id"])
            if kind == "rate_limit":
                state = "pending"
                await c.execute(
                    "UPDATE outbox SET first_send=NULL WHERE id=$1", row["id"]
                )
            if (
                row["intention_id"]
                and state == "sending"
                and kind not in ("forbidden", "rate_limit")
            ):
                state = "uncertain"
            if (
                kind == "forbidden"
                or n >= self.world.cfg["retry_limit"]
                and (not row["intention_id"] or state == "sending")
            ):
                state = (
                    "uncertain"
                    if state == "sending" and kind != "forbidden"
                    else "failed"
                )
            if (
                row["intention_id"]
                and isinstance(e, ValueError)
                and n >= self.world.cfg["retry_limit"]
            ):
                state = "failed"
                kind = "wording_abandoned"
            await c.execute(
                "UPDATE outbox SET attempts=$2,due=$3,state=$4,error=$5,evaluated_at=$6 WHERE id=$1",
                row["id"],
                n,
                at + timedelta(seconds=delay),
                state,
                kind,
                at,
            )
            log("delivery.retry", ref=row["id"], reason=kind, attempt=n)
        return True

    async def defer(self, c, row, decision, at):
        runtime.stage("defer", outcome="eligibility exit")
        await c.execute(
            """UPDATE decision_trace SET eligibility=$2,blocks=$3,retry_at=$4,outcome=$5
            WHERE origin=$1 OR intention_id=$6""",
            row["origin"],
            decision.decision,
            list(decision.blocking_conditions),
            decision.retry_at,
            "expired" if decision.decision == "CANCEL" else "deferred",
            row["intention_id"],
        )
        await c.execute(
            "UPDATE outbox SET state=$2,due=$3,error=$4,evaluated_at=$5 WHERE id=$1",
            row["id"],
            ("uncertain" if row["state"] == "sending" else "expired")
            if decision.decision == "CANCEL"
            else row["state"],
            decision.retry_at
            or at + timedelta(seconds=self.world.cfg["heartbeat_seconds"]),
            decision.reason,
            at,
        )
