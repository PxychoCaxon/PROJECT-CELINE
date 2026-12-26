from datetime import timedelta

from .checkins import consider
from .contracts import Incoming, Proposal, Record
from .db import count, enqueue, event
from .world import DAY, MINUTE, Slot, World
from .intentions import form_social
from . import assessment, temporal, visual_store, world_experience
from .autonomy import advance_needs, discretionary, opportunities


class Engine:
    def __init__(self, world, card_hash):
        self.world = world
        self.card_hash = card_hash

    async def transition(self, c, row, status, at, cause=None):
        await c.execute(
            "UPDATE commitment SET status=$2,cause=$3 WHERE id=$1",
            row["id"],
            status,
            cause,
        )
        await event(
            c,
            at,
            "appointment." + status,
            row["id"],
            previous=row["status"],
            cause=cause,
        )

    async def study_outreach(self, c, activity, at):
        cfg = self.world.cfg
        if (
            not cfg["proactive"]
            or not cfg.get("retention", True)
            or self.world.rng("study:" + at.isoformat()).random()
            >= cfg.get("study_outreach_chance", 0)
        ):
            return
        # A completed assessment is relevant only to a participant who expressed an interest.
        target = await c.fetchrow(
            """SELECT i.* FROM memory m JOIN inbound i ON i.id=m.source
            WHERE NOT m.superseded AND i.guild IS NULL AND i.at>$1 AND i.at<$2
            AND (m.fact ~* '(interested|curious|like hearing|want to hear)')
            AND (m.fact ~* '(studies|study|assessment|the org)')
            AND NOT EXISTS(SELECT 1 FROM outbox o WHERE o.author=i.author AND o.reason IN ('study','checkin')
                           AND (o.expires>$3 OR (o.reason='study' AND o.state IN ('sent','uncertain'))))
            AND NOT EXISTS(SELECT 1 FROM inbound recent WHERE recent.author=i.author AND recent.at>$2)
            AND NOT EXISTS(SELECT 1 FROM commitment k WHERE k.author=i.author AND k.status IN ('active','confirmed')
                           AND k.starts<$4 AND k.ends>$5)
            ORDER BY i.at DESC LIMIT 1""",
            at - 30 * DAY,
            at - timedelta(hours=12),
            at - timedelta(hours=cfg["study_outreach_cooldown_hours"]),
            at + DAY,
            at,
        )
        if target:
            exp = await c.fetchrow(
                "SELECT id,origin FROM experience WHERE activity_id=$1", activity["id"]
            )
            if not exp:
                return
            hours = cfg["social_intention_hours"]
            iid = await form_social(
                c,
                exp["origin"],
                "SHARE_EXPERIENCE",
                target,
                at,
                hours,
                0.6,
                "The participant expressed interest in assessment results.",
                {"experience": exp["id"]},
            )
            key = "study:" + str(activity["id"])
            await enqueue(
                c,
                key,
                target,
                "study",
                str(activity["id"]),
                at,
                at + timedelta(hours=hours),
            )
            await c.execute(
                "UPDATE outbox SET intention_id=$2,origin=$3 WHERE id=$1",
                key,
                iid,
                exp["origin"],
            )

    async def settle(self, c, at):
        rows = await c.fetch(
            """SELECT * FROM commitment WHERE
            (status='confirmed' AND starts <= $1) OR (status='active' AND ends <= $1)
            ORDER BY starts,id""",
            at,
        )
        for row in rows:
            if row["status"] == "active":
                delivered = await c.fetchval(
                    """SELECT EXISTS(SELECT 1 FROM outbox o WHERE o.state='sent' AND
                        o.author=$2 AND o.channel=$3 AND o.sent_at >= $4 AND o.sent_at < $5
                        AND ((o.ref=$1 AND o.reason=$6) OR ($6='arrival' AND o.reason='reply'
                        AND EXISTS(SELECT 1 FROM inbound i WHERE i.id=o.ref AND i.at >= $4 AND i.at < $5))))""",
                    row["id"],
                    row["author"],
                    row["channel"],
                    row["starts"],
                    row["ends"],
                    "followup" if row["kind"] == "followup" else "arrival",
                )
                fulfilled = delivered and (row["attended"] or row["kind"] == "followup")
                cause = "window elapsed without contact"
                if fulfilled:
                    cause = (
                        "follow-up delivered"
                        if row["kind"] == "followup"
                        else "both participants attended"
                    )
                elif row["attended"]:
                    cause = "participant attended, but delivery was not confirmed"
                elif delivered:
                    cause = "arrival delivered, participant did not attend"
                await self.transition(
                    c, row, "fulfilled" if fulfilled else "missed", at, cause
                )
                continue
            incident = await c.fetchrow(
                "SELECT * FROM incident WHERE starts <= $1 AND ends > $1 LIMIT 1", at
            )
            should_check = (
                row["kind"] == "conversation"
                and row["priority"] < 90
                and await c.fetchval(
                    "SELECT EXISTS(SELECT FROM activity WHERE kind='session' AND status='completed' AND ends BETWEEN $1 AND $2)",
                    at - DAY,
                    at,
                )
                and not await c.fetchval(
                    "SELECT EXISTS(SELECT FROM incident WHERE starts>$1 AND starts <= $2)",
                    at - 30 * DAY,
                    at,
                )
                and self.world.rng("incident:" + row["id"]).random()
                < self.world.cfg["interruption_chance"]
            )
            if not incident and should_check:
                incident = await c.fetchrow(
                    """INSERT INTO incident VALUES($1,$2,$3,$4) RETURNING *""",
                    row["id"],
                    at,
                    at + MINUTE * self.world.cfg["interruption_minutes"],
                    "the org. required an unscheduled interface check",
                )
                await event(
                    c,
                    at,
                    "incident.started",
                    row["id"],
                    cause=incident["cause"],
                    ends=incident["ends"].isoformat(),
                )
            if incident:
                await self.transition(c, row, "missed", at, incident["cause"])
                await enqueue(
                    c,
                    "explain:" + row["id"],
                    row,
                    "explanation",
                    row["id"],
                    incident["ends"],
                    incident["ends"] + DAY,
                )
            else:
                await self.transition(c, row, "active", at)
                reason = "arrival" if row["kind"] == "conversation" else "followup"
                await enqueue(
                    c, reason + ":" + row["id"], row, reason, row["id"], at, row["ends"]
                )

    async def select(self, c, at, chat_until):
        routine = self.world.routine(at)
        incident = await c.fetchrow(
            "SELECT * FROM incident WHERE starts <= $1 AND ends > $1 LIMIT 1", at
        )
        active = await c.fetchrow(
            "SELECT * FROM commitment WHERE status='active' ORDER BY starts LIMIT 1"
        )
        upcoming = await c.fetchval(
            "SELECT min(starts) FROM commitment WHERE status='confirmed' AND starts>$1",
            at,
        )
        if incident:
            return Slot(
                "check",
                at,
                min(incident["ends"], upcoming or incident["ends"]),
                incident["cause"],
            ), incident["appointment"]
        if active:
            return Slot(
                "talk" if active["attended"] else "waiting",
                at,
                active["ends"],
                "reserved appointment",
            ), active["id"]
        stop = min(routine.end, upcoming or routine.end)
        if (
            chat_until
            and chat_until > at
            and self.world.activities[routine.kind][2] < 70
        ):
            return Slot("talk", at, min(stop, chat_until), "conversation chosen"), None
        if routine.kind in ("read", "rest", "review", "exercise"):
            paused = await c.fetchrow(
                """SELECT a.id,a.kind,a.reason,w.paused_until FROM world w
                JOIN activity a ON a.id=w.paused_activity WHERE w.paused_until>$1""",
                at,
            )
            if paused:
                return Slot(
                    paused["kind"],
                    at,
                    min(stop, paused["paused_until"]),
                    paused["reason"],
                ), None
        available = Slot(routine.kind, routine.start, stop, routine.reason)
        routine = await discretionary(c, self.world, available, at)
        end = min(stop, routine.end)
        return Slot(routine.kind, at, end, routine.reason, routine.comparison), None

    async def advance(self, c, at, *, batch=False):
        """Caller owns a transaction. The singleton row serializes every calendar mutation."""
        await c.execute(
            """INSERT INTO world(id,cursor_at,identity_hash,policy) VALUES(1,$1,$2,$3)
            ON CONFLICT DO NOTHING""",
            at,
            self.card_hash,
            self.world.cfg,
        )
        state = await c.fetchrow("SELECT * FROM world WHERE id=1 FOR UPDATE")
        if (
            state["policy"] != self.world.cfg
            or state["identity_hash"] != self.card_hash
        ):
            # Replay elapsed time using the rules in force when the server stopped.
            if state["cursor_at"] < at:
                prior = Engine(
                    World(state["policy"], historical=True), state["identity_hash"]
                )
                activity = await prior.advance(c, at, batch=batch)
                state = await c.fetchrow("SELECT * FROM world WHERE id=1")
                if state["cursor_at"] < at:
                    return activity
            await c.execute(
                "UPDATE outbox SET due=$1 WHERE intention_id IS NOT NULL AND state='pending' AND due>$1",
                at,
            )
            await c.execute(
                "UPDATE world SET policy=$1,identity_hash=$2 WHERE id=1",
                self.world.cfg,
                self.card_hash,
            )
            await event(c, at, "world.reconfigured", card=self.card_hash)
        cursor = state["cursor_at"]
        target = max(at, cursor)
        if batch:
            target = min(target, cursor + DAY * 2)
        elif target - cursor > DAY * 2:
            raise RuntimeError("scheduler catching up")
        activity = await c.fetchrow(
            "SELECT * FROM activity WHERE id=$1", state["current_activity"]
        )
        while True:
            await self.settle(c, cursor)
            draw_finished = activity and activity["kind"] == "draw" and activity["ends"] <= cursor
            if draw_finished:
                await visual_store.checkpoint(c, activity, cursor, None, "completed")
            missed = await c.fetchval(
                "SELECT paused_activity FROM world WHERE paused_until <= $1",
                cursor,
            )
            if missed:
                await c.execute(
                    "UPDATE world SET paused_activity=NULL,paused_until=NULL WHERE id=1"
                )
                await event(c, cursor, "activity.resume_window_elapsed", str(missed))
            slot, appointment = await self.select(c, cursor, state["chat_until"])
            same = (
                activity
                and activity["ends"] > cursor
                and activity["kind"] == slot.kind
                and activity["commitment"] == appointment
                and activity["reason"] == slot.reason
            )
            if same:
                if activity["ends"] != slot.end:
                    await c.execute(
                        "UPDATE activity SET ends=$2 WHERE id=$1",
                        activity["id"],
                        slot.end,
                    )
            else:
                if activity:
                    status = (
                        "completed" if activity["ends"] <= cursor else "interrupted"
                    )
                    if (
                        activity["commitment"] is None
                        and appointment
                        and self.world.routine(cursor).kind == activity["kind"]
                    ):
                        status = "interrupted"
                    await c.execute(
                        "UPDATE activity SET ends=$2,status=$3 WHERE id=$1",
                        activity["id"],
                        cursor,
                        status,
                    )
                    origin = await event(
                        c,
                        cursor,
                        "activity." + status,
                        str(activity["id"]),
                        activity=activity["kind"],
                    )
                    if (
                        status == "interrupted"
                        and slot.kind == "talk"
                        and not appointment
                        and activity["kind"] in ("read", "rest", "review", "exercise")
                    ):
                        await c.execute(
                            "UPDATE world SET paused_activity=$1,paused_until=$2 WHERE id=1",
                            activity["id"],
                            activity["ends"],
                        )
                    if activity["kind"] == "draw" and not draw_finished:
                        await visual_store.checkpoint(c, activity, cursor, origin, status)
                    if status == "completed":
                        await world_experience.completed(
                            c, self.world, activity, cursor, origin, at
                        )
                    elif activity["kind"] == "session" and self.world.cfg.get("causal_assessments"):
                        await assessment.finish(c, activity, cursor, interrupted=True)
                    if (
                        activity["kind"] == "session"
                        and status == "completed"
                        and at - cursor < timedelta(hours=2)
                    ):
                        await self.study_outreach(c, activity, cursor)
                activity = await c.fetchrow(
                    """INSERT INTO activity(kind,starts,ends,reason,commitment,status)
                    VALUES($1,$2,$3,$4,$5,'active') RETURNING *""",
                    slot.kind,
                    cursor,
                    slot.end,
                    slot.reason,
                    appointment,
                )
                await c.execute("UPDATE world SET version=version+1 WHERE id=1")
                started = await event(
                    c,
                    cursor,
                    "activity.started",
                    str(activity["id"]),
                    activity=slot.kind,
                    reason=slot.reason,
                    **({"choice": slot.comparison} if slot.comparison else {}),
                )
                if slot.kind == "session" and "sharing_weights" in self.world.cfg:
                    descriptor = await world_experience.prepare(c, self.world, activity, started)
                    await c.execute("UPDATE activity SET assessment=$2 WHERE id=$1", activity["id"], descriptor)
                if slot.kind == "draw":
                    key = slot.reason.removeprefix("independent: drawing ")
                    worked = await c.fetchval(
                        """SELECT EXISTS(SELECT FROM event WHERE kind='visual.checkpoint' AND ref=$1)""", key
                    )
                    await event(c, cursor, "visual.resumed" if worked else "visual.started", key,
                                parent_id=started)
                if not appointment and slot.kind != "talk":
                    paused = await c.fetchval(
                        """SELECT a.id FROM world w JOIN activity a ON a.id=w.paused_activity
                        WHERE a.kind=$1 AND a.reason=$2 AND w.paused_until>$3""",
                        slot.kind,
                        slot.reason,
                        cursor,
                    )
                    if paused:
                        await c.execute(
                            "UPDATE world SET paused_activity=NULL,paused_until=NULL WHERE id=1"
                        )
                        await event(
                            c,
                            cursor,
                            "activity.resumed",
                            str(paused),
                            parent_id=started,
                        )
                await opportunities(c, self.world, activity, cursor, at, started)
                if slot.kind in ("rest", "read") and cursor <= at < slot.end:
                    await consider(c, self.world, at)
            boundary = slot.end
            if slot.kind == "session" and self.world.cfg.get("causal_assessments"):
                decision_at = await c.fetchval(
                    """SELECT decision_at FROM assessment_episode
                    WHERE activity_id=$1 AND status='presented'""", activity["id"],
                )
                if decision_at is not None:
                    if decision_at <= cursor:
                        await assessment.act(c, self.world, activity, cursor)
                    else:
                        boundary = min(boundary, decision_at)
            elapsed = (min(target, boundary) - cursor).total_seconds()
            if elapsed > 0:
                state_needs = await c.fetchval("SELECT needs FROM world")
                await c.execute(
                    "UPDATE world SET needs=$1 WHERE id=1",
                    advance_needs(state_needs, slot.kind, elapsed),
                )
            if target < boundary:
                break
            cursor = boundary
            activity = await c.fetchrow(
                "SELECT * FROM activity WHERE id=$1", activity["id"]
            )
        await c.execute(
            "UPDATE world SET cursor_at=$1,current_activity=$2 WHERE id=1",
            target,
            activity["id"],
        )
        await temporal.elapse(c, target, self.world.cfg)
        return await c.fetchrow("SELECT * FROM activity WHERE id=$1", activity["id"])

    async def receive(self, c, message: Incoming, at, *, spoken=False):
        activity = await self.advance(c, at)
        cfg = self.world.cfg
        priority = self.world.activities[activity["kind"]][2]
        due = activity["ends"] if priority >= 80 else at
        delay = self.world.rng(message["id"]).uniform(
            0.5, 2 if activity["kind"] == "talk" else 5
        )
        inserted = await c.fetchval(
            """INSERT INTO inbound(id,author,channel,guild,body,at,due,attachments)
            VALUES($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT DO NOTHING RETURNING id""",
            message["id"],
            message["author"],
            message["channel"],
            message["guild"],
            message["body"],
            message["at"],
            due if spoken else due + timedelta(seconds=max(cfg.get("debounce_seconds", 1.2), delay)),
            message.get("attachments", []),
        )
        if not inserted:
            await count(c, at, "duplicate_inbound")
            return False
        origin = await event(
            c,
            message["at"],
            "voice.turn.received" if spoken else "discord.message.received",
            inserted,
            actor=message["author"],
        )
        if message.get("attachments"):
            await event(
                c,
                message["at"],
                "discord.image.received",
                inserted,
                actor=message["author"],
                parent_id=origin,
            )
        await temporal.observe(c, message, priority >= 80, cfg)
        appointment = await c.fetchrow("SELECT * FROM commitment WHERE status='active'")
        same_party = appointment and all(
            appointment[k] == message[k] for k in ("author", "channel")
        )
        if same_party and appointment["starts"] <= message["at"] < appointment["ends"]:
            await c.execute(
                "UPDATE commitment SET attended=true WHERE id=$1", appointment["id"]
            )
            await self.advance(c, at)
        elif appointment and not same_party:
            await c.execute(
                "UPDATE inbound SET due=$2 WHERE id=$1", inserted, appointment["ends"]
            )
        return True

    async def action(self, c, msg: Record, proposal: Proposal, at):
        await self.advance(c, at)
        action = proposal["action"]
        if action == "none":
            return None
        if action == "preference":
            await c.execute(
                """INSERT INTO preference VALUES($1,$2,$3,$4)
                ON CONFLICT(author) DO UPDATE SET quiet_start=excluded.quiet_start,
                quiet_end=excluded.quiet_end,outreach=excluded.outreach""",
                msg["author"],
                *proposal["quiet_hours"],
                proposal["outreach"],
            )
            await c.execute(
                "UPDATE outbox SET due=$2 WHERE author=$1 AND intention_id IS NOT NULL AND state='pending'",
                msg["author"],
                at,
            )
            return "i'll use those contact settings."
        target = proposal.get("target")
        old = (
            await c.fetchrow(
                """SELECT * FROM commitment WHERE id=$1 AND author=$2 AND channel=$3
            AND status IN ('confirmed','clarify')""",
                target,
                msg["author"],
                msg["channel"],
            )
            if target
            else None
        )
        if target and not old:
            return "which arrangement did you mean?"
        if action in ("cancel", "reschedule") and not old:
            return "which arrangement did you mean?"
        if action == "cancel":
            await self.transition(c, old, "cancelled", at, "participant cancelled")
            await self.advance(c, at)
            return "all right. that's off."
        expression = proposal["time"]
        start = self.world.resolve(expression, msg["at"])
        end = start + MINUTE * proposal["minutes"] if start else None
        if start and (start <= at or start > at + self.world.cfg["horizon_days"] * DAY):
            return "give me another date. that one's outside my calendar."

        async def free(begin, finish):
            return self.world.available_window(begin, finish) and not await c.fetchval(
                """SELECT EXISTS(SELECT 1 FROM commitment WHERE status IN ('confirmed','active')
                AND starts < $2 AND ends > $1 AND id IS DISTINCT FROM $3)
                OR EXISTS(SELECT 1 FROM incident WHERE starts < $2 AND ends > $1)""",
                begin,
                finish,
                old["id"] if old else None,
            )

        if start and not await free(start, end):
            alternative = end
            for _ in range(96):
                if await free(alternative, alternative + (end - start)):
                    return (
                        "i'm occupied then. how about " + self.label(alternative) + "?"
                    )
                alternative += MINUTE * 15
            return "that time's occupied. give me another window."
        if old and start:
            await self.transition(c, old, "rescheduled", at, "replaced by " + msg["id"])
        status = "confirmed" if start else "clarify"
        await c.execute(
            """INSERT INTO commitment(id,author,channel,guild,kind,created,starts,ends,zone,expression,status,evidence,priority)
            VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)""",
            msg["id"],
            msg["author"],
            msg["channel"],
            msg["guild"],
            proposal["kind"],
            at,
            start,
            end,
            self.world.zone.key,
            expression,
            status,
            proposal.get("evidence", msg["body"])[:500],
            95
            if any(
                s in msg["body"].casefold()
                for s in ("high priority", "must not miss", "do not miss")
            )
            else 70,
        )
        await event(
            c,
            at,
            "appointment." + status,
            msg["id"],
            starts=start.isoformat() if start else None,
            replaces=old["id"] if old and start else None,
        )
        await self.advance(c, at)
        if not start:
            return "what date and time did you mean, exactly? include am or pm."
        return self.label(start) + (
            " works. i'll message you then."
            if proposal["kind"] == "followup"
            else " works. i'll be here."
        )

    def label(self, at):
        return (
            at.astimezone(self.world.zone).strftime("%a %d %b at %I:%M %p %Z").lower()
        )
