"""Bind corrections to consequential claims that reached an authorized participant."""

from datetime import timedelta

from .db import enqueue


async def capture(c, row, body, at):
    if row["guild"] or not row["intention_id"] or row["reason"] != "discovery":
        return
    # Bind the exact claim to a delivered message. Recalled context by itself did not reach the participant.
    await c.execute(
        """INSERT INTO belief_exposure(message_id,proposition_id,claim,communicated_at)
        SELECT DISTINCT ON (p.id) o.id,p.id,p.claim,$3
        FROM outbox o JOIN intention i ON i.id=o.intention_id
        JOIN memory_provenance s ON s.origin=i.origin
        JOIN memory m ON m.id=s.memory_id JOIN epistemic_proposition p ON p.id=m.proposition_id
        WHERE o.id=$1 AND o.state='sent' AND i.kind='SHARE_DISCOVERY'
        AND i.payload->>'purpose'='SHARE_PRACTICAL_DISCOVERY'
        AND p.author IS NULL AND length(p.claim) BETWEEN 24 AND 600
        AND strpos($2,p.claim)>0
        ORDER BY p.id,m.id LIMIT 2 ON CONFLICT DO NOTHING""",
        row["id"], body, at,
    )


async def queue(c, target, confidence, status, evidence, revision, origin, at):
    if (
        target["confidence"] - confidence < 0.11999
        or evidence.weight < 2
        or not evidence.passage
        or (status != "contested" and not status.endswith(" contradicted"))
    ):
        return
    exposures = await c.fetch(
        """SELECT DISTINCT ON (o.author,o.channel) o.id,o.author,o.channel,o.guild,b.claim
        FROM belief_exposure b JOIN outbox o ON o.id=b.message_id
        WHERE b.proposition_id=$1 AND b.communicated_at BETWEEN $2 AND $3 AND o.state='sent'
        ORDER BY o.author,o.channel,b.communicated_at DESC,o.id DESC""",
        target["id"], at - timedelta(days=30), at,
    )
    for exposure in exposures:
        key = f"correction:{target['id']}:{exposure['id']}"
        expires = at + timedelta(days=3)
        # The same exposure receives at most one correction, even after retries or further fluctuations.
        intention = await c.fetchval(
            """INSERT INTO intention(identity,origin,kind,author,channel,motivation,evidence_refs,
            payload,priority,created_at,updated_at,earliest_at,expires_at)
            VALUES($1,$2,'CORRECT_BELIEF',$3,$4,'Material evidence changed a claim previously shared.',
            ARRAY[$2::bigint],$5,.8,$6,$6,$6,$7)
            ON CONFLICT(identity) DO NOTHING RETURNING id""",
            key, origin, exposure["author"], exposure["channel"],
            {"message": exposure["id"], "proposition": target["id"], "revision": revision}, at, expires,
        )
        if intention is None:
            continue
        wording = (
            f'i want to qualify something i said earlier. i said “{exposure["claim"]}”\n\n'
            f'the later evidence includes this passage: “{evidence.passage}”\n\n'
            "i'm less confident in my earlier claim. treat it as unsettled."
        )
        await enqueue(c, key, exposure, "social", exposure["id"], at, expires, wording)
        await c.execute(
            """UPDATE outbox SET intention_id=$2,origin=$3,topic=$4,decision='CORRECT_BELIEF' WHERE id=$1""",
            key, intention, origin, f"proposition:{target['id']}",
        )


async def pending(c, intention):
    return await c.fetchval(
        """SELECT EXISTS(
            SELECT FROM intention i JOIN belief_exposure b ON b.message_id=i.payload->>'message'
            JOIN epistemic_proposition p ON p.id=b.proposition_id
            JOIN outbox original ON original.id=b.message_id
            JOIN epistemic_revision r ON r.id::text=i.payload->>'revision' AND r.proposition_id=p.id
            WHERE i.id=$1 AND i.kind='CORRECT_BELIEF' AND (i.author,i.channel)=(original.author,original.channel)
            AND (p.status='contested' OR p.status LIKE '% contradicted') AND p.confidence<=r.confidence
        )""",
        intention,
    )
