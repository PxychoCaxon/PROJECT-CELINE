"""One bounded, transactional checkpoint per pass, including empty days and multiple scopes."""

from datetime import date, datetime, timedelta

from .cognition import RETAIN, decide, retention, string
from . import epistemics, goals, mental_state
from .db import event
from .observatory import runtime
from .knowledge import importance, link, remember, retrieve

EPISODE = """Compress these chronological records into one episode. Retain specific decisions, explicit
preferences, contradictions, open questions, obligations and evidence keys. Distinguish speaker
and inferred association. Output one field summary (a string of at most 900 characters).
Return an empty summary for routine exchanges without lasting significance."""

SELECT_BATCH = """Evaluate this batch of original records before it is summarized. Return summary
(up to 900 characters, may be empty) and candidates (up to three, may be empty).
Each candidate has kind (observation, contradiction, question, preference, obligation,
association or failed_prediction), key (the exact supplied record key), quote (verbatim
record excerpt, <= 500 characters), topic (<= 80), fact (<= 600), importance and
confidence (0..1). Preserve speaker and uncertainty. A contradiction flags a dispute
to revisit and an association stays tentative. Skip routine or duplicate material."""


def selected_batch(raw, episode):
    candidates = raw.get("candidates")
    if set(raw) != {"summary", "candidates"} or not isinstance(candidates, list) or len(candidates) > 3:
        raise ValueError("reflection candidates")
    records = dict(episode)
    result = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise ValueError("reflection candidate")
        kind = candidate.get("kind")
        if kind not in (
            "observation", "contradiction", "question", "preference", "obligation",
            "association", "failed_prediction",
        ):
            raise ValueError("reflection candidate kind")
        key = string(candidate, "key", 500)
        quote = string(candidate, "quote", 500)
        if key not in records or quote not in records[key]:
            raise ValueError("reflection evidence")
        decision = retention({
            "action": "CREATE", "ref": None,
            **{k: candidate[k] for k in ("topic", "fact", "importance", "confidence")},
        }, set())
        result.append((kind, key, quote, decision))
    return string(raw, "summary", 900, True), result


async def checkpoint(c, job, state):
    runtime.stage("checkpoint")
    await c.execute(
        "UPDATE event SET checkpoint=$2,status='pending',due=at,attempts=0 WHERE id=$1",
        job["id"],
        state,
    )


async def apply(
    c, job, decision, scope, at, category, *, source=None, record_key=None,
    source_item=None, provenance_origin=None, passage=None, evidence=None, identity_suffix="",
):
    action = decision["action"]
    if action == "NO_ACTION":
        return None
    author, channel = scope
    earlier = (
        await c.fetchrow(
            "SELECT * FROM memory WHERE id=$1 AND author IS NOT DISTINCT FROM $2 AND channel IS NOT DISTINCT FROM $3",
            decision["ref"],
            author,
            channel,
        )
        if decision["ref"]
        else None
    )
    if decision["ref"] and not earlier:
        return None
    if action == "ARCHIVE":
        if earlier["inferred"] and earlier["importance"] < 0.45:
            await c.execute(
                "UPDATE memory SET superseded=true WHERE id=$1", earlier["id"]
            )
            await event(
                c,
                at,
                "memory.archived",
                str(earlier["id"]),
                actor=author or "self",
                parent_id=job["id"],
            )
        return None
    if action == "CREATE":
        existing = await c.fetchval(
            """SELECT id FROM memory WHERE author IS NOT DISTINCT FROM $1
            AND channel IS NOT DISTINCT FROM $2 AND category=$3 AND NOT superseded
            AND lower(fact)=lower($4) ORDER BY id LIMIT 1""",
            author,
            channel,
            category,
            decision["fact"],
        )
        if existing:
            await c.execute(
                "INSERT INTO memory_evidence VALUES($1,$2,$3,'reencounter') ON CONFLICT DO NOTHING",
                existing,
                job["id"],
                at,
            )
            if record_key:
                await epistemics.provenance(
                    c, existing, provenance_origin or job["id"], record_key,
                    source_item, passage or (evidence.passage if evidence else None),
                )
            return existing
    # Scoped derived records carry their own topic key, leaving explicit participant facts authoritative.
    key = f"{category}:{job['id']}:{author}:{channel}:" + str(source or "") + identity_suffix
    item = await remember(
        c,
        key=key,
        kind=category,
        origin=job["id"],
        at=at,
        topic=decision["topic"]
        if author is None
        else decision["topic"] + " [" + str(job["id"]) + "]",
        fact=decision["fact"],
        confidence=min(0.75, decision["confidence"]),
        importance=decision["importance"],
        author=author,
        channel=channel,
        source=source,
    )
    if item and record_key:
        await epistemics.provenance(
            c, item, provenance_origin or job["id"], record_key,
            source_item, passage or (evidence.passage if evidence else None),
        )
    if item and source_item:
        await epistemics.proposition(c, item)
    if earlier and item:
        relation = {
            "MERGE": "SUPPORTS",
            "UPDATE": "RELATED_TO",
            "CONTRADICT": "CONTRADICTS",
        }.get(action, "RELATED_TO")
        await link(
            c, earlier["id"], item, relation, provenance_origin or job["id"],
            decision["confidence"], at, evidence=evidence,
        )
    return item


async def step(c, job, at, world, model):
    day = date.fromisoformat(job["detail"]["day"])
    start = world.day(day)[0].start
    end = world.day(day + timedelta(days=1))[0].start
    s = dict(job["checkpoint"])
    if not s:
        scopes = await c.fetch(
            """SELECT author,channel FROM inbound WHERE at>=$1 AND at<$2
            UNION SELECT author,channel FROM outbox WHERE sent_at>=$1 AND sent_at<$2 AND reason!='webhook'
            UNION SELECT author,channel FROM memory WHERE author IS NOT NULL AND at>=$1 AND at<$2
            UNION SELECT k.author,k.channel FROM commitment k JOIN event e ON e.ref=k.id
            WHERE e.kind LIKE 'appointment.%' AND e.at>=$1 AND e.at<$2 ORDER BY 1,2""",
            start,
            end,
        )
        s = dict(
            scopes=[["", ""]] + [[r["author"], r["channel"]] for r in scopes],
            scope=0,
            stage="extract",
            part=0,
            level=0,
            offset=0,
            selection_first=True,
        )
    author, channel = s["scopes"][s["scope"]]
    args = (job["id"], author, channel)
    if s["stage"] == "extract":
        runtime.stage("extract")
        # Page every record, including all delivered participant-visible wording, without mixing scopes.
        rows = await c.fetch(
            """SELECT * FROM (
            SELECT at,'in:'||id AS key,body AS text FROM inbound WHERE author=$1 AND channel=$2
            UNION ALL SELECT sent_at,'out:'||id,body FROM outbox WHERE author=$1 AND channel=$2 AND state='sent' AND reason!='webhook'
            UNION ALL SELECT at,'mem:'||id,category||' '||topic||' '||fact FROM memory
                WHERE coalesce(author,'')=$1 AND coalesce(channel,'')=$2
            UNION ALL SELECT e.at,'evt:'||e.id,e.kind||' '||e.detail::text FROM event e
                WHERE ($1='' AND ((e.actor='world' AND e.kind LIKE 'activity.%') OR
                    (e.actor='self' AND e.kind IN ('rss.examined','youtube.examined','web.examined','interest.updated'))))
                OR EXISTS(SELECT FROM inbound i WHERE i.id=e.ref AND i.author=$1 AND i.channel=$2)
            UNION ALL SELECT x.occurred_at,'experience:'||x.id,x.kind||' '||x.facts::text||' '||x.outcome::text
                FROM experience x WHERE coalesce(x.author,'')=$1 AND coalesce(x.channel,'')=$2
                AND x.significance >= $7
            UNION ALL SELECT at,'visual:'||id,observations::text FROM inbound WHERE author=$1 AND channel=$2 AND observations!='[]'
            UNION ALL SELECT r.ready_at,'drawing:'||r.id,concat('Drawing: ',r.specification->>'title',
                ' | revision ',r.number,' | ',r.reason,' | uncertainty ',r.uncertainty::text)
                FROM visual_artifact a JOIN visual_revision r ON r.artifact_id=a.id
                WHERE $8 AND coalesce(a.author,'')=$1 AND coalesce(a.channel,'')=$2 AND r.ready_at IS NOT NULL
            ) records WHERE at>=$3 AND at<$4 AND (at,key)>($5,$6) ORDER BY at,key LIMIT 12""",
            author,
            channel,
            start,
            end,
            datetime.fromisoformat(s["last_at"])
            if s.get("last_at")
            else start - timedelta(seconds=1),
            s.get("last_key", ""),
            world.cfg["experience_significance"],
            world.cfg.get("visual_enabled", False),
        )
        if rows:
            offset = s.get("chars", 0)
            episode = []
            remaining = 4000
            for r in rows:
                if episode and (
                    remaining < 200 or r["at"] - rows[0]["at"] > timedelta(minutes=45)
                ):
                    break
                body = r["text"] or ""
                piece = body[offset : offset + remaining]
                episode.append((r["key"], piece))
                remaining -= len(piece)
                if offset + len(piece) < len(body):
                    s["chars"] = offset + len(piece)
                    break
                s.update(last_at=r["at"].isoformat(), last_key=r["key"], chars=0)
                offset = 0
            candidates = []
            if not author and all(v.startswith("activity.") for _, v in episode):
                summary = " ".join(k + " " + v[:65] for k, v in episode)
            elif s.get("selection_first"):
                summary, candidates = await decide(
                    model, "reflection", SELECT_BATCH, {"record": episode},
                    lambda raw: selected_batch(raw, episode),
                )
            else:
                summary = await decide(
                    model,
                    "reflection",
                    EPISODE,
                    {"record": episode},
                    lambda raw: string(raw, "summary", 900, True),
                )
            async with c.transaction():
                for index, (kind, key, quote, candidate) in enumerate(candidates):
                    if candidate["importance"] < world.cfg["retention_threshold"]:
                        continue
                    category = "hypothesis" if kind == "association" else "impression" if author else "episode"
                    await apply(
                        c, job, candidate, (author or None, channel or None), at, category,
                        record_key=key, passage=quote, identity_suffix=f":{s['part']}:{index}",
                    )
                await c.execute(
                    "INSERT INTO reflection_segment VALUES($1,$2,$3,0,$4,$5) ON CONFLICT DO NOTHING",
                    *args,
                    s["part"],
                    summary,
                )
                s["part"] += 1
                await checkpoint(c, job, s)
            return False
        s.update(stage="select" if s.get("selection_first") else "synthesize", part=0, level=0)
    if s["stage"] == "synthesize":
        runtime.stage("synthesize")
        rows = await c.fetch(
            """SELECT summary FROM reflection_segment WHERE run=$1 AND author=$2 AND channel=$3
            AND level=$4 ORDER BY part LIMIT 6 OFFSET $5""",
            *args,
            s["level"],
            s["part"] * 6,
        )
        if rows:
            notes = [r["summary"] for r in rows if r["summary"]]
            merged = (
                await decide(
                    model,
                    "reflection",
                    EPISODE
                    + " Look across episodes for recurring themes and unresolved conflicts.",
                    {"episodes": notes},
                    lambda raw: string(raw, "summary", 900, True),
                )
                if len(notes) > 1
                else next(iter(notes), "")
            )
            async with c.transaction():
                await c.execute(
                    "INSERT INTO reflection_segment VALUES($1,$2,$3,$4,$5,$6) ON CONFLICT DO NOTHING",
                    *args,
                    s["level"] + 1,
                    s["part"],
                    merged,
                )
                s["part"] += 1
                await checkpoint(c, job, s)
            return False
        if s["part"] > 1:
            s.update(level=s["level"] + 1, part=0)
            await checkpoint(c, job, s)
            return False
        s.update(stage="select", level=s["level"] + 1)
    decision = None
    note = None
    if s["stage"] == "select" and not s.get("selection_first"):
        note = await c.fetchval(
            "SELECT summary FROM reflection_segment WHERE run=$1 AND author=$2 AND channel=$3 AND level=$4 AND part=0",
            *args, s["level"],
        )
    if note:
        runtime.stage("select")
        related = await retrieve(c, author or None, channel or None, note, at)
        evidence = await c.fetch(
            """SELECT x.facts::text AS description,coalesce(x.significance,0) AS significance,
            EXISTS(SELECT FROM goal g WHERE x.origin=ANY(g.evidence_refs)
              AND g.status='ACTIVE' AND g.author IS NOT DISTINCT FROM x.author
              AND g.channel IS NOT DISTINCT FROM x.channel)::int AS goal_relevance
            FROM experience x WHERE x.occurred_at >= $1 AND x.occurred_at < $2
            AND x.author IS NOT DISTINCT FROM $3 AND x.channel IS NOT DISTINCT FROM $4
            ORDER BY x.significance DESC NULLS LAST,x.id DESC LIMIT 8""",
            start, end, author or None, channel or None,
        )
        priority = importance(note, related, world.cfg["importance_weights"], evidence)
        if priority >= world.cfg["retention_threshold"]:
            decision = await decide(
                model,
                "reflection",
                RETAIN
                + " Look for ongoing patterns or evidence that qualifies an earlier judgment. Dream-derived connections are hypotheses only.",
                {
                    "episode": note,
                    "memories": related,
                    "candidate_importance": priority,
                    **await mental_state.snapshot(c, at, (author, channel)),
                },
                lambda raw: retention(raw, {m["id"] for m in related}),
            )
    association = None
    if s["stage"] == "associate":
        runtime.stage("associate")
        sources = await c.fetch(
            """SELECT id,topic,fact FROM memory WHERE author IS NULL AND at>=$1 AND at<$2
            AND category IN ('rss','web','youtube') AND NOT superseded ORDER BY importance DESC,id LIMIT 8""",
            start,
            end,
        )
        if len(sources) >= 2:
            allowed = {r["id"] for r in sources}

            def hypothesis(raw):
                refs = raw.get("refs")
                claim = string(raw, "hypothesis", 500, True)
                if (
                    not isinstance(refs, list)
                    or len(refs) > 3
                    or any(type(r) is not int or r not in allowed for r in refs)
                ):
                    raise ValueError("invalid association evidence")
                if claim and len(set(refs)) < 2:
                    raise ValueError("an association needs two sources")
                test = string(raw, "test", 300, True) if "test" in raw else ""
                boundary = string(raw, "boundary", 300, True) if "boundary" in raw else ""
                return claim, refs, test, boundary

            association = await decide(
                model,
                "reflection",
                """Consider a tentative connection between these source memories.
Return hypothesis (up to 500 characters), refs (two or three supplied IDs),
test (an observable result that could falsify the connection, up to 300 characters)
and boundary (where the analogy may fail, up to 300 characters).
Leave test and boundary blank when the association is only creative or speculative.
Abstain with an empty hypothesis and empty refs. Do not assert a verified finding.""",
                {"sources": [dict(r) for r in sources]},
                hypothesis,
            )
    async with c.transaction():
        if decision:
            await apply(
                c,
                job,
                decision,
                (author or None, channel or None),
                at,
                "impression" if author else "episode",
            )
        if not author and s["stage"] == "select" and world.cfg["dream_associations"]:
            s["stage"] = "associate"
            await checkpoint(c, job, s)
            return False
        if association and association[0]:
            claim, refs, test, boundary = association
            item = await remember(
                c,
                key="hypothesis:" + str(job["id"]),
                kind="hypothesis",
                origin=job["id"],
                at=at,
                topic="tentative association",
                fact=claim,
                confidence=0.35,
                importance=0.4,
            )
            if item:
                for ref in set(refs):
                    await link(c, ref, item, "DISCOVERED_THROUGH", job["id"], 0.35, at)
                    await epistemics.provenance(c, item, job["id"], f"mem:{ref}")
            if item and test and boundary:
                question = "Can this proposed connection survive the following test? " + test
                qid = await c.fetchval(
                    """INSERT INTO research_question(question,origin,topic,updated,event_origin)
                    VALUES($1,$2,$3,$4,$5) ON CONFLICT DO NOTHING RETURNING id""",
                    question,
                    item,
                    next(r["topic"] for r in sources if r["id"] == refs[0]),
                    at,
                    job["id"],
                )
                if qid:
                    await goals.create(
                        c,
                        world,
                        at,
                        job["id"],
                        "EXPLORE",
                        question,
                        claim,
                        0.4,
                        {"hypothesis_limit": boundary, "discriminating_test": test},
                        qid,
                    )
        if s["scope"] + 1 < len(s["scopes"]):
            s.update(
                scope=s["scope"] + 1,
                stage="extract",
                part=0,
                level=0,
                last_at=None,
                last_key="",
                chars=0,
            )
            await checkpoint(c, job, s)
            return False
        runtime.stage("finalize")
        await c.execute("DELETE FROM reflection_segment WHERE run=$1", job["id"])
        await c.execute(
            "UPDATE event SET status='done',checkpoint='{}' WHERE id=$1", job["id"]
        )
        await event(
            c, at, "memory.consolidation.completed", job["ref"], parent_id=job["id"]
        )
        await c.execute(
            "UPDATE research_question SET status='abandoned' WHERE status='open' AND updated<$1",
            at - timedelta(days=30),
        )
        await c.execute("""UPDATE goal SET status='ABANDONED' FROM research_question q
            WHERE goal.question_id=q.id AND q.status='abandoned' AND goal.status IN ('ACTIVE','SUSPENDED')""")
        await c.execute(
            "UPDATE interest SET weight=greatest(.1,weight*.998) WHERE weight<.6 AND last_used<$1",
            at - timedelta(days=7),
        )
    return True
