"""Recent independent state available even on unrelated conversational turns."""


async def context(c, author, channel, at, threshold):
    experiences = await c.fetch(
        """SELECT id,kind,facts,outcome,interpretation,reaction FROM experience
        WHERE occurred_at<=$3 AND (author IS NULL OR (author=$1 AND channel=$2))
        ORDER BY (significance >= $4) DESC,occurred_at DESC,id DESC LIMIT 3""",
        author,
        channel,
        at,
        threshold,
    )
    intentions = await c.fetch(
        """SELECT i.id,i.kind,i.motivation,i.priority,i.evidence_refs,
        i.payload->>'purpose' AS purpose,m.title
        FROM intention i LEFT JOIN media_item m ON m.key=i.payload->>'item'
        WHERE author=$1 AND channel=$2 AND status IN ('PENDING','DEFERRED') AND expires_at>$3
        AND i.kind NOT IN ('DEFER_RESPONSE','SHARE_ARTIFACT')
        ORDER BY priority DESC LIMIT 3""",
        author,
        channel,
        at,
    )
    goals = await c.fetch(
        """SELECT id,kind,description,motivation,progress FROM goal
        WHERE status='ACTIVE' AND (author IS NULL OR (author=$1 AND channel=$2))
        ORDER BY priority DESC LIMIT 5""",
        author,
        channel,
    )
    thoughts = await c.fetch(
        """SELECT q.id,q.topic,q.question,left(q.interpretation,280) AS interpretation,
        CASE q.status WHEN 'resolved' THEN 'RESOLVED' WHEN 'exhausted' THEN 'ABANDONED'
        ELSE CASE WHEN q.updated < $1::timestamptz - interval '14 days' THEN 'DORMANT' ELSE 'ACTIVE' END END AS status,
        q.salience,q.next_action,q.depth,q.updated,q.event_origin,
        ARRAY(SELECT r.origin FROM research_evidence r WHERE r.question_id=q.id
              ORDER BY r.origin DESC LIMIT 4) AS evidence_refs
        FROM research_question q WHERE q.updated<=$1
        ORDER BY (q.status='open') DESC,q.salience DESC,q.updated DESC LIMIT 3""",
        at,
    )
    return {
        "active_goals": [dict(r) for r in goals],
        "recent_experiences": [dict(r) for r in experiences],
        "pending_intentions": [dict(r) for r in intentions],
        "thought_threads": [dict(r) for r in thoughts],
    }
