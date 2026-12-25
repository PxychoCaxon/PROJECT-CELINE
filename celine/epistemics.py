"""Validate provenance and revise scoped propositions inside the caller's transaction."""

from dataclasses import dataclass
import re

from . import corrections
from .db import event


@dataclass(frozen=True)
class Evidence:
    kind: str
    assessment: str
    weight: int = 0
    independence_key: str | None = None
    source_item: str | None = None
    passage: str | None = None


def reading_evidence(item, assessment):
    """The model may assess a checked quote, but cannot attest independence."""
    if not assessment:
        return Evidence("reported", "No assessed source passage", source_item=item)
    passage = assessment["quote"]
    doi = re.search(r"\b10\.\d{4,9}/[-._;()/:a-zA-Z0-9]+", passage, re.IGNORECASE)
    work = doi.group().rstrip(".)").casefold() if doi else None
    return Evidence(
        "reported",
        assessment["reason"],
        {"limited": 1, "substantial": 2}[assessment["quality"]],
        "work:" + work if work else None,
        item,
        passage,
    )


async def provenance(c, memory, origin, key, source_item=None, passage=None):
    parent = key.removeprefix("mem:") if key.startswith("mem:") else ""
    await c.execute(
        """INSERT INTO memory_provenance(memory_id,origin,record_key,source_item,passage,parent_memory)
        VALUES($1,$2,$3,$4,$5,(
            SELECT a.id FROM memory a JOIN memory b ON b.id=$1
            WHERE a.id=$6 AND a.id<b.id
            AND (a.author IS NULL OR (a.author,a.channel)=(b.author,b.channel))
        )) ON CONFLICT DO NOTHING""",
        memory, origin, key, source_item, passage, int(parent) if parent.isascii() and parent.isdecimal() else None,
    )


def belief_state(initial, roots):
    """Apply bounded ordinal offsets from the initial state. Fold uncertain roots together."""
    supporting = contradicting = unknown_support = unknown_oppose = 0
    contested = False
    for root in roots:
        support, oppose = root["support"] or 0, root["oppose"] or 0
        contested |= bool(support and oppose)
        key = root["independence_key"] or ""
        if key.startswith("observation:"):
            supporting += support if not oppose else 0
            contradicting += oppose if not support else 0
        else:
            unknown_support = max(unknown_support, support)
            unknown_oppose = max(unknown_oppose, oppose)
    supporting += unknown_support
    contradicting += unknown_oppose
    contested |= bool(supporting and contradicting)
    difference = max(-5, min(5, supporting - contradicting))
    confidence = round(max(0, min(1, initial + 0.08 * difference)), 6)
    if contested:
        status = "contested"
    elif difference:
        direction = "supported" if difference > 0 else "contradicted"
        level = "tentatively" if abs(difference) == 1 else "moderately" if abs(difference) < 4 else "strongly"
        status = level + " " + direction
    else:
        status = "unresolved"
    return confidence, status


def claim_identity(memory):
    kind = memory["category"]
    if kind in ("rss", "web", "youtube"):
        kind = "reported"
    return kind, " ".join(memory["fact"].split())


async def proposition(c, memory_id):
    memory = await c.fetchrow(
        """SELECT id,author,channel,category,fact,confidence,at,proposition_id
        FROM memory WHERE id=$1 FOR NO KEY UPDATE""", memory_id,
    )
    identity = memory["proposition_id"]
    if identity is None:
        kind, claim_key = claim_identity(memory)
        identity = await c.fetchval(
            """INSERT INTO epistemic_proposition(author,channel,claim_kind,claim_key,claim,
                initial_confidence,confidence,created_at)
            VALUES($1,$2,$3,$4,$5,$6,$6,$7)
            ON CONFLICT(author,channel,claim_kind,claim_key) DO UPDATE SET claim_key=excluded.claim_key
            RETURNING id""",
            memory["author"], memory["channel"], kind, claim_key, memory["fact"],
            memory["confidence"], memory["at"],
        )
        await c.execute("UPDATE memory SET proposition_id=$2 WHERE id=$1", memory_id, identity)
    return await c.fetchrow("SELECT * FROM epistemic_proposition WHERE id=$1 FOR UPDATE", identity)


async def revise(c, earlier, later, relation, origin, at, evidence=None):
    """Record opposed or supporting information even when it cannot move confidence."""
    target = await proposition(c, earlier)
    source = await c.fetchrow(
        "SELECT source, category FROM memory WHERE id=$1", later,
    )
    if source["category"] in ("hypothesis", "episode", "impression", "opinion"):
        evidence = Evidence("derived", "Interpretation or hypothesis")
    elif evidence is None and source["source"]:
        evidence = Evidence("testimony", "Participant statement, independence unknown")
    elif evidence is None:
        evidence = Evidence("unknown", "Independent observation unverified")
    added = await c.fetchval(
        """INSERT INTO epistemic_evidence(proposition_id,evidence_memory,origin,relation,kind,
                independence_key,source_item,passage,assessment,weight,at)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) ON CONFLICT DO NOTHING RETURNING id""",
        target["id"], later, origin, relation, evidence.kind, evidence.independence_key,
        evidence.source_item, evidence.passage, evidence.assessment, evidence.weight, at,
    )
    if added is None or evidence.weight == 0:
        return
    if evidence.independence_key and await c.fetchval(
        """SELECT EXISTS(SELECT FROM epistemic_evidence
        WHERE proposition_id=$1 AND independence_key=$2 AND relation=$3 AND weight>0 AND id<$4)""",
        target["id"], evidence.independence_key, relation, added,
    ):
        return
    roots = await c.fetch(
        """SELECT independence_key,
            max(weight) FILTER (WHERE relation='SUPPORTS') AS support,
            max(weight) FILTER (WHERE relation='CONTRADICTS') AS oppose
        FROM (
            SELECT DISTINCT ON (coalesce(independence_key, 'source:' || source_item, 'uncertain'), relation)
                independence_key, relation, weight
            FROM epistemic_evidence WHERE proposition_id=$1 AND weight>0
            ORDER BY coalesce(independence_key, 'source:' || source_item, 'uncertain'), relation, id
        ) unique_reports GROUP BY independence_key""",
        target["id"],
    )
    confidence, status = belief_state(target["initial_confidence"], roots)
    if abs(target["confidence"] - confidence) < 0.000001 and target["status"] == status:
        return
    await c.execute(
        """UPDATE epistemic_proposition SET confidence=$2,status=$3,revised_at=$4 WHERE id=$1""",
        target["id"], confidence, status, at,
    )
    revision = await c.fetchval(
        """INSERT INTO epistemic_revision(proposition_id,evidence_id,previous_confidence,
                   confidence,previous_status,status,at) VALUES($1,$2,$3,$4,$5,$6,$7) RETURNING id""",
        target["id"], added, target["confidence"], confidence, target["status"], status, at,
    )
    revision_event = await event(
        c, at, "memory.belief.revised", str(earlier), parent_id=origin,
        actor=target["author"] or "self",
        proposition=target["id"], evidence=later, relation=relation,
        prior_confidence=target["confidence"], confidence=confidence, status=status,
    )
    if target["author"] is None:
        await corrections.queue(c, target, confidence, status, evidence, revision, revision_event, at)
