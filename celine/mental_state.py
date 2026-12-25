"""Bounded subjective state and the transactional cognitive event journal."""

import math
from .observatory import runtime
from datetime import datetime, timedelta

from .db import log

PRIVATE = ("", "")
SILENT = {"DEFER", "WAIT", "NO_ACTION"}
TURN = """For ordinary turns choose social: REPLY, ASK_QUESTION, ACKNOWLEDGE, RESUME_TOPIC,
DEFER, WAIT, DECLINE, END_CONVERSATION or NO_ACTION. Evaluate interruption cost using the
current activity, needs and private concerns. A greeting can just be acknowledged.
DEFER means the participant still needs a response at a later opportunity. WAIT means
the next move belongs to the participant. A relevant pending intention can fit naturally
in a speaking turn. If including one, return its integer id in incorporate_intention and
include its purpose in your intended points. Omit this field when no intention fits.
When incorporating a discovery, optionally return separate_source_link: true if sending
its source after the reply would read naturally.
Return cognition: {interpretation, motivation, purpose, points, tone, length, question_required,
memory_ids, concern, relation, valence, activation}. For a speaking action give the actual
thought in points (1–3 short phrases) and what saying it achieves in purpose.
Use length 'brief' or 'normal'. Only reference integer memory ids from supplied records.
Use concern only for an unresolved matter worth revisiting and relation only for a tentative,
evidence-based observation about this interaction or relationship. Omit either when unchanged.
Use valence [-1,1] and activation [0,1] only for a reasoned emotional change. A routine turn
may leave affect and concerns unchanged. Do not output a draft or invent personal history."""


def phrase(value, limit):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
        raise ValueError("invalid cognitive text")
    return value.strip()


def magnitude(value, low, high):
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise ValueError("invalid cognitive magnitude")
    return value


def validate(raw, allowed, *, speaking=False):
    fields = {
        "interpretation": 280,
        "motivation": 220,
        "purpose": 160,
        "tone": 64,
        "concern": 180,
        "relation": 220,
        "resolve": 180,
    }
    if not isinstance(raw, dict) or raw.keys() - (
        fields.keys()
        | {
            "length",
            "question_required",
            "points",
            "memory_ids",
            "valence",
            "activation",
        }
    ):
        raise ValueError("invalid cognitive appraisal")
    result = {
        key: phrase(raw[key], limit)
        for key, limit in fields.items()
        if raw.get(key) is not None and raw[key] != ""
    }
    ids = raw.get("memory_ids", [])
    if (
        not isinstance(ids, list)
        or len(ids) > 6
        or any(type(mid) is not int or mid not in allowed for mid in ids)
    ):
        raise ValueError("unsupported cognitive memory")
    result["memory_ids"] = list(dict.fromkeys(ids))
    points = raw.get("points", [])
    if not isinstance(points, list) or len(points) > 3:
        raise ValueError("invalid intended content")
    if points:
        result["points"] = [phrase(point, 260) for point in points]
    if "length" in raw:
        if raw["length"] not in ("brief", "normal"):
            raise ValueError("invalid expression length")
        result["length"] = raw["length"]
    if "question_required" in raw:
        if type(raw["question_required"]) is not bool:
            raise ValueError("invalid expression constraint")
        result["question_required"] = raw["question_required"]
    for key, low in (("valence", -1), ("activation", 0)):
        if key in raw:
            result[key] = magnitude(raw[key], low, 1)
    if speaking and not all(
        result.get(k) for k in ("interpretation", "motivation", "purpose", "points")
    ):
        raise ValueError("missing communicative purpose or content")
    return result


def memory_ids(snapshot):
    return {
        item["id"]
        for key in (
            "reported_facts",
            "beliefs_and_opinions",
            "participant_impressions",
            "active_memories",
            "episodic_memory",
        )
        for item in snapshot.get(key, [])
    }


def decay(state, updated, at):
    if not updated:
        return {}
    hours = max(0, (at - updated).total_seconds() / 3600)
    next_state = dict(state)
    for key in ("attention", "motivation"):
        if (
            key in state
            and (at - timestamp(state[key]["at"])).total_seconds() >= 36 * 3600
        ):
            next_state.pop(key)
    next_state["affect"] = {
        key: round(value * 2 ** (-hours / 12), 5)
        for key, value in state.get("affect", {}).items()
        if abs(value * 2 ** (-hours / 12)) >= 0.01
    }
    for key, days in (
        ("working_memory", 2),
        ("concerns", 14),
        ("autobiography", 30),
        ("relationship", 60),
    ):
        next_state[key] = [
            item
            for item in state.get(key, [])
            if at - timestamp(item["at"]) < timedelta(days=days)
        ]
    return next_state


def timestamp(value):
    return datetime.fromisoformat(value)


def transition(state, appraisal, source, at, observation):
    """Apply only the approved fields. Older observations preserve newer attention and affect."""
    state = dict(state)
    stamp = {"event": source, "at": observation.isoformat()}
    for key, field in (("attention", "interpretation"), ("motivation", "motivation")):
        old = state.get(key)
        if appraisal.get(field) and (not old or timestamp(old["at"]) <= observation):
            state[key] = {**stamp, "text": appraisal[field]}
    age_hours = max(0, (at - observation).total_seconds() / 3600)
    if age_hours <= 36:
        affect = dict(state.get("affect", {}))
        for key, low in (("valence", -1), ("activation", 0)):
            if key in appraisal:
                influence = 0.4 * 2 ** (-age_hours / 12)
                affect[key] = round(
                    max(low, min(1, affect.get(key, 0) + appraisal[key] * influence)), 5
                )
        state["affect"] = affect
    for key, field, limit, value_key in (
        ("concerns", "concern", 4, "text"),
        ("relationship", "relation", 4, "text"),
        ("working_memory", "memory_ids", 6, "id"),
        ("autobiography", "experience", 4, "id"),
    ):
        prior = state.get(key, [])
        if key == "concerns" and appraisal.get("resolve"):
            prior = [
                item
                for item in prior
                if item["text"] != appraisal["resolve"]
                or timestamp(item["at"]) > observation
            ]
        value = appraisal.get(field)
        values = (value if isinstance(value, list) else [value]) if value else []
        latest = sorted(
            [*prior, *({**stamp, value_key: v} for v in values)],
            key=lambda x: x["at"],
            reverse=True,
        )
        state[key] = list({item[value_key]: item for item in reversed(latest)}.values())
        state[key].sort(key=lambda item: item["at"], reverse=True)
        state[key] = state[key][:limit]
    return state


async def load(c, at, scope=PRIVATE):
    row = await c.fetchrow(
        "SELECT version,updated_at,state FROM cognitive_state WHERE (author,channel)=($1,$2)",
        *scope,
    )
    return (
        (row["version"], decay(row["state"], row["updated_at"], at)) if row else (0, {})
    )


async def memories(c, ids, scope):
    if not ids:
        return []
    rows = await c.fetch(
        """SELECT m.id,m.topic,left(m.fact,420) AS fact,m.category,m.origin,m.inferred,
            coalesce(p.confidence,m.confidence) AS confidence,p.status AS belief_status
        FROM memory m LEFT JOIN epistemic_proposition p ON p.id=m.proposition_id
        WHERE m.id=ANY($1::bigint[]) AND NOT m.superseded AND (m.author IS NULL OR (m.author,m.channel)=($2,$3))
        ORDER BY array_position($1::bigint[],m.id)""",
        ids,
        *scope,
    )
    return [dict(row) for row in rows]


async def snapshot(c, at, scope, *, retention=True):
    private_version, private = await load(c, at)
    version, scoped = (
        await load(c, at, scope) if scope != PRIVATE else (private_version, {})
    )
    ids = list(
        dict.fromkeys(
            item["id"]
            for state in (scoped, private)
            for item in state.get("working_memory", [])
        )
    )[:6]
    autobiographical = await c.fetch(
        """SELECT id,kind,interpretation,outcome FROM experience
        WHERE id=ANY($1::bigint[]) AND author IS NULL ORDER BY occurred_at DESC,id DESC""",
        [item["id"] for item in private.get("autobiography", [])][:3],
    )
    return {
        "cognitive_version": {"private": private_version, "scoped": version},
        "subjective_state": private,
        "relational_state": scoped if retention else {},
        "active_memories": await memories(c, ids, scope) if retention else [],
        "autobiographical_experiences": [dict(row) for row in autobiographical],
    }


async def queue(
    c, identity, kind, origin, occurred, due, scope=PRIVATE, observation=None
):
    return await c.fetchval(
        """INSERT INTO cognitive_event(identity,kind,origin,occurred_at,due,author,channel,observation)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT(identity) DO NOTHING RETURNING id""",
        identity,
        kind,
        origin,
        occurred,
        due,
        *scope,
        observation or {},
    )


async def lock(c, versions, scope, at):
    """Compare both versions under short row locks, private first for every caller."""
    for target, version in [(PRIVATE, versions["private"])] + (
        [(scope, versions["scoped"])] if scope != PRIVATE else []
    ):
        await c.execute(
            """INSERT INTO cognitive_state(author,channel,updated_at) VALUES($1,$2,$3)
            ON CONFLICT DO NOTHING""",
            *target,
            at,
        )
        current = await c.fetchval(
            "SELECT version FROM cognitive_state WHERE (author,channel)=($1,$2) FOR UPDATE",
            *target,
        )
        if current != version:
            return False
    return True


async def commit(
    c, eid, kind, scope, versions, appraisal, action, at, occurred, *, retain=True
):
    """Caller owns the transaction and already holds the version locks."""
    claimed = await c.fetchval(
        """UPDATE cognitive_event SET processed_at=$2 WHERE id=$1 AND processed_at IS NULL
        AND (author,channel)=($3,$4) RETURNING id""",
        eid,
        at,
        *scope,
    )
    if not claimed:
        return False
    version, state = await load(c, at, scope)
    after = transition(state, appraisal, eid, at, occurred) if retain else {}
    await c.execute(
        """UPDATE cognitive_state SET version=version+1,state=$3,updated_at=$4
        WHERE (author,channel)=($1,$2)""",
        *scope,
        after,
        at,
    )
    changes = {
        k: after.get(k)
        for k in state.keys() | after.keys()
        if state.get(k) != after.get(k)
    }
    await c.execute(
        """INSERT INTO cognitive_transition(event_id,version,private_version,action,appraisal,changes,memory_ids)
        VALUES($1,$2,$3,$4,$5,$6,$7)""",
        eid,
        version + 1,
        versions["private"],
        action,
        appraisal
        if retain
        else {
            key: appraisal[key]
            for key in ("purpose", "points", "tone", "length", "question_required")
            if key in appraisal
        },
        changes,
        appraisal.get("memory_ids", []) if retain else [],
    )
    log(
        "cognition.transition",
        event_id=eid,
        kind=kind,
        version=version + 1,
        action=action,
    )
    return True


async def decision(c, event_id, scope):
    row = await c.fetchrow(
        """SELECT t.appraisal,t.memory_ids,t.version FROM cognitive_transition t
        JOIN cognitive_event e ON e.id=t.event_id WHERE t.event_id=$1 AND (e.author,e.channel)=($2,$3)""",
        event_id,
        *scope,
    )
    if not row:
        return None
    evidence = await memories(c, row["memory_ids"], scope)
    if len(evidence) != len(row["memory_ids"]):
        return None
    return {
        **{
            key: row["appraisal"][key]
            for key in ("purpose", "points", "tone", "length", "question_required")
            if key in row["appraisal"]
        },
        "evidence": evidence,
        "state_version": row["version"],
    }


async def private_appraisal(c, item, state, threshold):
    observation = item["observation"]
    kind = item["kind"]
    if kind == "visual_rendered":
        ready = await c.fetchval(
            """SELECT EXISTS(SELECT FROM visual_revision r JOIN visual_artifact a ON a.id=r.artifact_id
            WHERE r.id=$1 AND r.ready_at IS NOT NULL AND a.author IS NULL)""",
            observation["revision"],
        )
        return {"interpretation": "Completed a visual synthesis."} if ready else {}
    if "experience" in observation:
        exp = await c.fetchrow(
            """SELECT kind,facts,outcome,significance,interpretation FROM experience
            WHERE id=$1 AND author IS NULL""",
            observation["experience"],
        )
        if not exp or (exp["significance"] or 0) < threshold:
            return {}
        result = {"experience": observation["experience"]}
        if kind == "experience_appraised":
            result["interpretation"] = (exp["interpretation"] or "")[:280]
            result.update(
                {
                    field: observation[field]
                    for field in ("concern", "motivation", "activation", "valence")
                    if field in observation
                }
            )
        elif exp["kind"] == "session":
            result["interpretation"] = (
                exp["interpretation"]
                or (
                    "Completed an assessment in "
                    + exp["facts"].get("domain", "the scheduled protocol")
                )
            )[:280]
        elif exp["kind"] == "investigation":
            result["interpretation"] = exp["outcome"]["observation"]
        return result
    if kind == "belief_revised":
        source = await memories(
            c, [observation["memory"]], (item["author"], item["channel"])
        )
        return {"memory_ids": [entry["id"] for entry in source]}
    if kind in ("rss.examined", "youtube.examined", "web.examined"):
        if not observation.get("topic") or observation.get("coverage") in (
            "unavailable",
            "metadata only",
        ):
            return {}
        sources = await c.fetch(
            """SELECT id FROM memory WHERE author IS NULL AND NOT superseded
            AND origin=(SELECT cause FROM event WHERE id=$1) ORDER BY importance DESC,id LIMIT 3""",
            item["origin"],
        )
        return {
            "interpretation": ("Examined material on " + observation["topic"])[:280],
            "memory_ids": [row["id"] for row in sources],
        }
    if kind == "memory.consolidation.completed":
        sources = await c.fetch(
            """SELECT id,topic FROM memory WHERE origin=$1 AND author IS NULL AND NOT superseded
            AND category IN ('episode','opinion','hypothesis','dream')
            ORDER BY importance DESC,id LIMIT 3""",
            observation.get("reflection"),
        )
        return {"memory_ids": [row["id"] for row in sources]}
    if kind == "elapsed" and state.get("concerns"):
        thought = state["concerns"][0]
        return {"motivation": ("Revisit " + thought["text"])[:220]}
    return {}


async def work(c, world, at):
    """Drain canonical consequences even while the model or participant is absent."""
    private_version, private = await load(c, at)
    day = at.astimezone(world.zone).date()
    start = world.day(day)[0].start
    await queue(c, f"elapsed:{day}", "elapsed", None, start, at)
    item = await c.fetchrow(
        """SELECT * FROM cognitive_event WHERE processed_at IS NULL AND due<=$1
        AND kind<>'participant_message' ORDER BY occurred_at,id LIMIT 1""",
        at,
    )
    if not item:
        return False
    runtime.stage("appraise")
    scope = item["author"], item["channel"]
    scoped_version = (
        private_version if scope == PRIVATE else (await load(c, at, scope))[0]
    )
    versions = {"private": private_version, "scoped": scoped_version}
    try:
        appraisal = await private_appraisal(
            c, item, private, world.cfg["experience_significance"]
        )
        action = (
            "REVISIT"
            if item["kind"] == "elapsed" and appraisal
            else "INTEGRATE"
            if appraisal
            else "NO_CHANGE"
        )
        async with c.transaction():
            runtime.stage("lock")
            if not await lock(c, versions, scope, at):
                return True
            await commit(
                c,
                item["id"],
                item["kind"],
                scope,
                versions,
                appraisal,
                action,
                at,
                item["occurred_at"],
                retain=scope == PRIVATE or world.cfg["retention"],
            )
            if item["kind"] == "elapsed":
                await c.execute(
                    """DELETE FROM cognitive_event e WHERE
                    (e.processed_at < $1::timestamptz - interval '90 days' AND NOT EXISTS(
                        SELECT FROM outbox o WHERE o.cognition_id=e.id AND o.state IN ('pending','sending')
                    )) OR (e.processed_at IS NULL AND e.kind='participant_message'
                        AND e.occurred_at < $1::timestamptz - interval '7 days'
                        AND NOT EXISTS(SELECT FROM inbound i
                            WHERE i.id=e.observation->'inbound'->>-1 AND i.state='pending'))""",
                    at,
                )
    except Exception as exc:
        delay = min(3600, 15 * 2 ** min(8, item["attempts"]))
        await c.execute(
            """UPDATE cognitive_event SET attempts=attempts+1,due=$2
            WHERE id=$1 AND processed_at IS NULL""",
            item["id"],
            at + timedelta(seconds=delay),
        )
        log("cognition.retry", event_id=item["id"], error=type(exc).__name__)
    return True
