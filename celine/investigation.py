"""Record progress by grounded findings and defer stalled investigations."""

from hashlib import sha256

from . import goals


async def record(c, question, origin, item, at, answer, assessment, contradicts, interpretation, stagnation_limit):
    current = await c.fetchval("SELECT status FROM research_question WHERE id=$1 FOR UPDATE", question)
    if current != "open":
        return None
    if await c.fetchval("SELECT EXISTS(SELECT FROM investigation_attempt WHERE origin=$1)", origin):
        return None
    challenge = bool(assessment and contradicts)
    passage = assessment["quote"] if challenge else answer
    fingerprint = sha256(" ".join(passage.split()).casefold().encode()).hexdigest() if passage else None
    repeated = fingerprint and await c.fetchval(
        """SELECT EXISTS(SELECT FROM investigation_attempt WHERE question_id=$1 AND passage_key=$2)
        OR EXISTS(SELECT FROM research_evidence WHERE question_id=$1 AND passage IS NOT NULL
            AND lower(regexp_replace(trim(passage), '\\s+', ' ', 'g'))=$3)""",
        question, fingerprint, " ".join(passage.split()).lower(),
    )
    if repeated:
        outcome, role = "repeated_passage", "investigated"
    elif challenge:
        outcome, role = "conflicting_evidence", "challenges"
    elif passage:
        outcome, role = "candidate_answer", "supports"
    else:
        outcome, role = "no_grounded_passage", "investigated"
    await c.execute(
        """INSERT INTO investigation_attempt(origin,question_id,source_item,passage_key,outcome,at)
        VALUES($1,$2,$3,$4,$5,$6)""",
        origin, question, item, fingerprint if not repeated else None, outcome, at,
    )
    await c.execute(
        """INSERT INTO research_evidence(question_id,origin,role,interpretation,passage)
        VALUES($1,$2,$3,$4,$5) ON CONFLICT DO NOTHING""",
        question, origin, role, interpretation, passage if role != "investigated" else None,
    )
    progressed = role != "investigated"
    stalled = not progressed and await c.fetchval(
        """SELECT count(*)=$2 AND bool_and(outcome IN ('repeated_passage','no_grounded_passage'))
        FROM (
            SELECT outcome FROM investigation_attempt WHERE question_id=$1
                AND origin>coalesce((SELECT max(origin) FROM research_evidence
                    WHERE question_id=$1 AND role='origin'),0)
            ORDER BY at DESC,origin DESC LIMIT $2
        ) recent""",
        question, stagnation_limit,
    )
    # A quote establishes what was reported. It cannot resolve a claim about the world.
    action = "DEFER" if stalled else "COMPARE_EVIDENCE" if progressed else "INVESTIGATE"
    await c.execute(
        """UPDATE research_question SET depth=depth+1,updated=$2,status=$3,next_action=$4,
        interpretation=CASE WHEN $5 THEN $6 ELSE interpretation END WHERE id=$1""",
        question, at, "exhausted" if stalled else "open", action, progressed, interpretation,
    )
    if progressed or stalled:
        goal = await c.fetchval("SELECT id FROM goal WHERE question_id=$1 AND status='ACTIVE'", question)
        if goal:
            if progressed:
                await goals.progress(c, goal, origin, at)
            else:
                await c.execute("UPDATE goal SET status='ABANDONED' WHERE id=$1 AND status='ACTIVE'", goal)
    return outcome
