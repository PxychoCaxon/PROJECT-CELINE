from datetime import timedelta

from . import mental_state, observation, self_state
from .db import event
from .knowledge import cognitive_recall, concepts


async def consolidate(c, msg, facts):
    for topic, fact, confidence in facts:
        source = next(
            (r["id"] for r in msg.get("parts", [msg]) if fact in r["body"]), None
        )
        if source is None:
            continue
        old = await c.fetchrow(
            """SELECT * FROM memory WHERE author=$1 AND channel=$2 AND topic=$3
            AND NOT superseded FOR UPDATE""",
            msg["author"],
            msg["channel"],
            topic,
        )
        if old and (old["fact"] == fact or old["at"] > msg["at"]):
            continue
        if old:
            await c.execute("UPDATE memory SET superseded=true WHERE id=$1", old["id"])
        origin = await event(
            c,
            msg["at"],
            "memory.corrected" if old else "memory.recorded",
            source,
            actor=msg["author"],
        )
        new = await c.fetchval(
            """INSERT INTO memory(author,channel,topic,fact,source,at,confidence,origin,concepts,confirmed)
            VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$6) RETURNING id""",
            msg["author"],
            msg["channel"],
            topic,
            fact,
            source,
            msg["at"],
            confidence,
            origin,
            concepts(topic + " " + fact),
        )
        if old:
            await c.execute(
                "INSERT INTO memory_link VALUES($1,$2,'CONTRADICTS',$3,$4,$5)",
                old["id"],
                new,
                origin,
                confidence,
                msg["at"],
            )


async def context(c, world, target, at, ref=None):
    from .visual import recall

    author, channel = target["author"], target["channel"]
    topic = target.get("body") or ""
    activity = await c.fetchrow("""SELECT kind,starts,ends,reason FROM activity
        WHERE status='active'""")
    subjective = await mental_state.snapshot(
        c, at, (author, channel), retention=world.cfg.get("retention", True)
    )
    memories = (
        await cognitive_recall(
            c, author, channel, topic, at, world.cfg["memory_limit"], subjective
        )
        if world.cfg.get("retention", True)
        else dict.fromkeys(
            (
                "reported_facts",
                "beliefs_and_opinions",
                "participant_impressions",
                "episodic_memory",
            ),
            (),
        )
    )
    thread = await c.fetchrow(
        "SELECT * FROM conversation_thread WHERE author=$1 AND channel=$2",
        author,
        channel,
    )
    interests = await c.fetch(
        "SELECT topic,weight FROM interest ORDER BY weight DESC,topic LIMIT 12"
    )
    calendar = await c.fetch(
        """SELECT id,kind,starts,ends,status,cause,expression,attended FROM commitment
        WHERE author=$1 AND channel=$2 ORDER BY (id IS NOT DISTINCT FROM $3) DESC,
        (status IN ('active','confirmed','clarify')) DESC, abs(extract(epoch FROM (starts-$4::timestamptz)))
        NULLS LAST, created DESC LIMIT 12""",
        author,
        channel,
        ref,
        at,
    )
    history = await c.fetch(
        """SELECT role,left(body,700) AS body,at FROM (
        SELECT 'participant' AS role,body,at FROM inbound WHERE author=$1 AND channel=$2 AND at <= $3
        UNION ALL SELECT 'celine',body,sent_at FROM outbox WHERE author=$1 AND channel=$2 AND state='sent'
        AND reason!='webhook' AND sent_at <= $3) AS messages ORDER BY at DESC LIMIT 10""",
        author,
        channel,
        target.get("at", at),
    )
    # Include the entire previous local day as a compact factual ledger for retrospective questions.
    local_day = at.astimezone(world.zone).date()
    since = world.day(local_day - timedelta(days=1))[0].start
    past = await c.fetch(
        """SELECT kind,starts,ends,status FROM activity WHERE ends>$1
        AND status!='active' ORDER BY starts DESC LIMIT 95""",
        since,
    )
    pref = await c.fetchrow(
        "SELECT quiet_start,quiet_end,outreach FROM preference WHERE author=$1", author
    )
    notices = await observation.view(c, "celine", "institution", at, limit=3)
    visual_enabled = world.cfg.get("visual_enabled") and world.cfg.get("visual_requested")
    visual_capability = "disabled"
    if visual_enabled:
        visual_capability = "artwork and diagrams" if world.cfg.get("visual_creative") else "diagrams"
    return {
        **await self_state.context(
            c, author, channel, at, world.cfg["experience_significance"]
        ),
        **subjective,
        "visual_capability": visual_capability,
        **({"visual_artifacts": await recall(c, world, target, at, topic)}
           if visual_enabled else {}),
        "now": at.astimezone(world.zone).isoformat(),
        "timezone": world.zone.key,
        "location": world.cfg["room"],
        "actors": world.cfg["actors"],
        "institutional_notices": [
            {"kind": row["kind"], "notice": row["content"], "observed_at": row["observed_at"]} for row in notices
        ],
        "current": dict(activity) if activity else None,
        "needs": await c.fetchval("SELECT needs FROM world"),
        "interests": [dict(r) for r in interests],
        "questions": [
            dict(r)
            for r in await c.fetch(
                "SELECT topic,question FROM research_question WHERE status='open' ORDER BY updated DESC LIMIT 3"
            )
        ],
        "thread": dict(thread) if thread else None,
        "gap_seconds": max(
            0, (thread["last_user"] - thread["previous_user"]).total_seconds()
        )
        if thread and thread["previous_user"]
        else None,
        "observations": target.get("observations", []),
        "history": [dict(r) for r in reversed(history)],
        **memories,
        "calendar": [dict(r) for r in calendar],
        "world_history": [
            [
                r["kind"],
                r["starts"].astimezone(world.zone).strftime("%m-%d %H:%M"),
                r["ends"].astimezone(world.zone).strftime("%H:%M"),
                r["status"],
            ]
            for r in past
        ],
        "contact": {
            "quiet_hours": [pref["quiet_start"], pref["quiet_end"]]
            if pref
            else world.cfg["quiet_hours"],
            "outreach": pref["outreach"] if pref else world.cfg["proactive"],
        },
    }
