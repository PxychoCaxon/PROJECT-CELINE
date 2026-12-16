"""Actor-scoped evidence and historical belief revisions."""

OFFER_RELIABILITY = "funded_assessments_take_place"


async def publish(c, observer, origin, subject, kind, at, content, reliability=1, *, available_at=None):
    await c.execute(
        """INSERT INTO world_observation
        (observer,origin,subject,kind,observed_at,available_at,content,reliability)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT DO NOTHING""",
        observer, origin, subject, kind, at, available_at or at, content, reliability,
    )


async def view(c, observer, subject, at, limit=20):
    rows = await c.fetch(
        """SELECT id,origin,kind,observed_at,content,reliability FROM world_observation
        WHERE observer=$1 AND subject=$2 AND available_at<=$3 ORDER BY available_at DESC,id DESC LIMIT $4""",
        observer, subject, at, limit,
    )
    return list(reversed(rows))


async def belief(c, observer, proposition, at):
    last = await c.fetchval(
        """SELECT estimate FROM world_belief_revision
        WHERE observer=$1 AND proposition=$2 AND revised_at<=$3
        ORDER BY revised_at DESC,observation DESC LIMIT 1""", observer, proposition, at,
    )
    return 0.5 if last is None else last


async def revise(c, observer, proposition, at, observation_origin, signal):
    evidence = await c.fetchrow(
        """SELECT id,reliability FROM world_observation
        WHERE observer=$1 AND origin=$2 AND available_at<=$3 ORDER BY id LIMIT 1""",
        observer, observation_origin, at,
    )
    if evidence is None:
        raise ValueError("Belief revision requires the actor's available evidence")
    prior = await belief(c, observer, proposition, at)
    estimate = prior + 0.12 * evidence["reliability"] * (signal - prior)
    await c.execute(
        """INSERT INTO world_belief_revision VALUES($1,$2,$3,$4,$5,$6,$7)
        ON CONFLICT DO NOTHING""", observer, proposition, evidence["id"], at, prior, estimate, signal,
    )
