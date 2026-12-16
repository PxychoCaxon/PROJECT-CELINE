"""Formation inside the transaction that commits the originating observation."""

from datetime import timedelta

from .db import enqueue


async def queue_discovery(c, world, experience_id, target, at, priority, *, reply_only=False):
    source = await c.fetchrow(
        """SELECT x.origin,x.facts,x.outcome,m.personal_reason,m.purpose
        FROM discovery_motivation m JOIN experience x ON x.id=m.experience_id
        WHERE x.id=$1 FOR UPDATE OF m""",
        experience_id,
    )
    facts = source["facts"]
    prior = await c.fetchrow(
        """SELECT i.id,i.status,i.last_reason FROM intention i JOIN media_item m ON m.key=i.payload->>'item'
        WHERE (i.author,i.channel)=($1,$2) AND i.kind='SHARE_DISCOVERY'
        AND (m.url=$3 OR m.key=$4) ORDER BY i.id DESC LIMIT 1""",
        target["author"], target["channel"], facts["url"], facts["item"],
    )
    lifetime = world.cfg["discovery_intention_hours"]
    expires = at + timedelta(hours=lifetime)
    if prior:
        if not reply_only or prior["status"] not in ("EXPIRED", "CANCELLED") or prior["last_reason"] not in (
            "expired", "turn_not_selected", "newer_turn",
        ):
            return None
        intention = prior["id"]
        await c.execute(
            """UPDATE intention SET status='PENDING',updated_at=$2,earliest_at=$2,expires_at=$3,
            priority=$4,last_reason='recalled' WHERE id=$1""",
            intention, at, expires, priority,
        )
    else:
        intention = await form_social(
            c, source["origin"], "SHARE_DISCOVERY", target, at, lifetime, priority,
            source["personal_reason"],
            {"item": facts["item"], "coverage": facts["coverage"],
             "note": source["outcome"]["observation"], "purpose": source["purpose"]},
        )
    await c.execute("UPDATE intention SET discovery_motivation=$2 WHERE id=$1", intention, experience_id)
    key = f"recall:{intention}:{target['id']}" if reply_only else f"share:{intention}"
    await enqueue(c, key, target, "discovery", facts["item"], expires if reply_only else at, expires)
    await c.execute(
        "UPDATE outbox SET origin=$2,topic=$3,evaluated=$4,intention_id=$5 WHERE id=$1",
        key, source["origin"], facts.get("topic"), target["at"], intention,
    )
    return intention


async def form_social(c, origin, kind, target, at, lifespan, priority, motivation, payload):
    author, channel = target["author"], target["channel"]
    if kind == "SHARE_DISCOVERY":
        valid = await c.fetchval(
            """SELECT EXISTS(SELECT FROM experience x JOIN media_item m
            ON m.key=x.facts->>'item' WHERE x.origin=$1 AND m.key=$2 AND x.facts->>'coverage'=$3
            AND x.outcome->'observation'=$4 AND x.kind=m.provider)""",
            origin,
            payload["item"],
            payload["coverage"],
            payload["note"],
        )
    elif kind == "ASK_QUESTION":
        valid = await c.fetchval(
            """SELECT EXISTS(SELECT FROM memory WHERE id=$1 AND author=$2
            AND channel=$3 AND origin=$4 AND NOT superseded)""",
            payload["memory"],
            author,
            channel,
            origin,
        )
    elif kind == "DEFER_RESPONSE":
        valid = await c.fetchval(
            "SELECT EXISTS(SELECT FROM inbound WHERE id=$1 AND author=$2 AND channel=$3)",
            payload["message"], author, channel,
        )
    elif kind == "SHARE_ARTIFACT":
        valid = await c.fetchval(
            """SELECT EXISTS(SELECT FROM visual_revision r JOIN visual_artifact a ON a.id=r.artifact_id
            JOIN event e ON e.kind='visual.rendered' AND e.ref=r.id
            JOIN memory m ON m.origin=$6 AND NOT m.superseded
            WHERE e.id=$1 AND a.id=$2 AND r.id=$3 AND r.ready_at IS NOT NULL
            AND a.author IS NULL AND m.author=$4 AND m.channel=$5 AND a.experience_id=$7)""",
            origin, payload["artifact"], payload["revision"], author, channel,
            payload["interest_origin"], payload["experience"],
        )
    elif kind in ("SHARE_EXPERIENCE", "RESUME_TOPIC", "INITIATE_CONVERSATION"):
        valid = await c.fetchval(
            """SELECT EXISTS(SELECT FROM experience WHERE id=$1 AND origin=$2
            AND (author IS NULL OR (author=$3 AND channel=$4)))""",
            payload["experience"],
            origin,
            author,
            channel,
        )
        if valid and kind == "RESUME_TOPIC":
            valid = await c.fetchval(
                "SELECT EXISTS(SELECT FROM conversation_thread WHERE source=$1 AND unresolved=$2 AND author=$3 AND channel=$4)",
                payload["message"],
                payload["topic"],
                author,
                channel,
            )
        if valid and kind == "INITIATE_CONVERSATION":
            valid = isinstance(payload.get("question"), str) and bool(payload["question"].strip())
    else:
        raise ValueError("unknown social intention")
    if not valid:
        raise ValueError("unsupported intention evidence")
    if kind == "SHARE_DISCOVERY":
        existing = await c.fetchval(
            """UPDATE intention SET evidence_refs=CASE WHEN $1=ANY(evidence_refs)
            THEN evidence_refs ELSE array_append(evidence_refs,$1) END,updated_at=$2,priority=greatest(priority,$3)
            WHERE kind=$4 AND status IN ('PENDING','DEFERRED') AND author=$5 AND channel=$6 AND payload->>'item'=$7
            RETURNING id""",
            origin,
            at,
            priority,
            kind,
            author,
            channel,
            payload["item"],
        )
        if existing:
            return existing
    identity = f"{origin}:{kind}:{target['author']}:{target['channel']}"
    return await c.fetchval(
        """INSERT INTO intention(identity,origin,kind,author,channel,motivation,evidence_refs,
        payload,priority,created_at,updated_at,earliest_at,expires_at)
        VALUES($1,$2,$3,$4,$5,$6,ARRAY[$2::bigint] || $11::bigint[],$7,$8,$9,$9,$9,$10)
        ON CONFLICT(identity) DO UPDATE SET identity=excluded.identity RETURNING id""",
        identity,
        origin,
        kind,
        target["author"],
        target["channel"],
        motivation,
        payload,
        priority,
        at,
        at + timedelta(hours=lifespan),
        [payload["interest_origin"]] if kind == "SHARE_ARTIFACT" else [],
    )
