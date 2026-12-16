"""Create and advance objectives only against canonical journal evidence."""

from datetime import timedelta


async def open_question(c, world, origin, topic, question, interpretation, at, priority, memory=None):
    existing = await c.fetchval(
        "SELECT id FROM research_question WHERE topic=$1 AND question=$2 AND status='open' LIMIT 1",
        topic, question,
    )
    if existing:
        return existing
    qid = await c.fetchval(
        """UPDATE research_question q SET status='open',next_action='COMPARE_EVIDENCE',
        updated=$4,interpretation=$5,salience=greatest(salience,$6)
        WHERE q.id=(
            SELECT candidate.id FROM research_question candidate
            WHERE candidate.topic=$1 AND candidate.question=$2 AND candidate.status='exhausted'
            AND EXISTS(SELECT FROM event e WHERE e.id=$3 AND e.at>candidate.updated AND e.at<=$4)
            AND NOT EXISTS(SELECT FROM research_evidence r WHERE r.question_id=candidate.id AND r.origin=$3)
            ORDER BY candidate.updated DESC,candidate.id DESC LIMIT 1
        ) AND q.status='exhausted' RETURNING q.id""",
        topic, question, origin, at, interpretation, priority,
    )
    if qid is None:
        dormant = await c.fetchval(
            """SELECT id FROM research_question WHERE topic=$1 AND question=$2 AND status='exhausted'
            ORDER BY updated DESC,id DESC LIMIT 1""", topic, question,
        )
        if dormant:
            return dormant
        qid = await c.fetchval(
            """INSERT INTO research_question(question,origin,topic,updated,event_origin,interpretation,salience)
            VALUES($1,$2,$3,$4,$5,$6,$7) ON CONFLICT DO NOTHING RETURNING id""",
            question, memory, topic, at, origin, interpretation, priority,
        )
    if qid:
        await c.execute(
            "INSERT INTO research_evidence(question_id,origin,role,interpretation) VALUES($1,$2,'origin',$3)",
            qid, origin, interpretation,
        )
        await research(c, world, qid, origin, {
            "question": question, "interpretation": interpretation,
            "uncertainty": question, "evidence": "",
        }, at, priority)
    return qid


async def create(
    c,
    world,
    at,
    origin,
    kind,
    description,
    motivation,
    priority,
    criteria,
    question=None,
    scope=(None, None),
):
    identity = f"{kind}:{origin}"
    await c.execute("SELECT pg_advisory_xact_lock(797011)")
    start = world.day(at.astimezone(world.zone).date())[0].start
    goal_id = await c.fetchval(
        """INSERT INTO goal(identity,origin,kind,description,motivation,priority,
        criteria,evidence_refs,created_at,review_at,question_id,author,channel)
        SELECT $1,$2,$3,$4,$5,$6,$7,ARRAY[$2::bigint],$8,$8,$9,$10,$11
        WHERE (SELECT count(*) FROM goal WHERE status='ACTIVE')<$12
        AND (SELECT count(*) FROM goal WHERE created_at>=$13)<$14
        ON CONFLICT(identity) DO NOTHING RETURNING id""",
        identity,
        origin,
        kind,
        description,
        motivation,
        priority,
        criteria,
        at,
        question,
        *scope,
        world.cfg.get("max_active_goals", 5),
        start,
        world.cfg.get("daily_new_goals", 2),
    )

    if goal_id and kind == "IMPROVE":
        await c.execute(
            """INSERT INTO intention(identity,origin,goal_id,kind,motivation,evidence_refs,
            payload,priority,created_at,updated_at,earliest_at,expires_at)
            VALUES($1,$2,$3,'PURSUE_GOAL',$4,ARRAY[$2::bigint],$5,$6,$7,$7,$7,$8)""",
            "practice:" + str(goal_id),
            origin,
            goal_id,
            motivation,
            {"goal": goal_id, "activity": "exercise"},
            priority,
            at,
            at + timedelta(days=world.cfg["working_days"]),
        )
    return goal_id


async def progress(c, goal_id, origin, at, complete=False, exhausted=False):
    return await c.fetchval(
        """UPDATE goal SET progress=progress+1,last_progress_at=$3,
        evidence_refs=array_append(evidence_refs,$2),status=CASE WHEN $4 THEN 'COMPLETED'
        WHEN $5 THEN 'ABANDONED' ELSE 'ACTIVE' END WHERE id=$1 AND status='ACTIVE'
        AND NOT ($2=ANY(evidence_refs)) RETURNING status""",
        goal_id,
        origin,
        at,
        complete,
        exhausted,
    )


async def research(c, world, question_id, origin, note, at, priority):
    kind = "UNDERSTAND" if note["uncertainty"] else "RESEARCH" if note["evidence"] else "EXPLORE"
    return await create(
        c,
        world,
        at,
        origin,
        kind,
        note["question"],
        note["interpretation"] or note["claim"],
        priority,
        {"requires": "source passage addressing question"},
        question_id,
    )
