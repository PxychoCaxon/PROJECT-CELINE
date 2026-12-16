"""Performance estimates with recorded evidence and bounded exploration."""

from .db import event


def condition(effort):
    return "adequate" if effort >= 3 else "limited"


def rank(strategies, preferred, history, verification, explore=False):
    sums = {strategy: [0.0, 0] for strategy in strategies}
    for row in history:
        if row["strategy"] in sums:
            total, count = sums[row["strategy"]]
            sums[row["strategy"]] = [total + row["performance"], count + 1]
    if explore:
        return min(strategies, key=lambda name: (sums[name][1], name))
    scores = {
        name: (total + (1.2 if name == preferred else 1.0)) / (count + 2)
        for name, (total, count) in sums.items()
    }
    if "seek_measurement" in scores:
        scores["seek_measurement"] += 0.15 * (0.5 - verification)
    return max(strategies, key=scores.get)


async def choose(c, world, activity, at, domain, effort, strategies, preferred, trust):
    history = await c.fetch(
        """SELECT strategy,performance FROM strategy_attempt
        WHERE domain=$1 AND decision_context=$2 AND occurred_at<$3 AND independent
        ORDER BY occurred_at DESC,activity_id DESC LIMIT 24""", domain, condition(effort), at,
    )
    verification = await c.fetchval(
        """SELECT estimate FROM development_revision WHERE domain=$1 AND observed_at<$2
        ORDER BY observed_at DESC,activity_id DESC LIMIT 1""", domain, at,
    )
    rng = world.rng(f"trial-exploration:v1:{domain}:{activity['starts'].isoformat()}")
    explore = bool(history) and len(strategies) > 1 and rng.random() < 0.12
    confidence = 0.8 * (0.5 if verification is None else verification) + 0.2 * trust
    return rank(strategies, preferred, history, confidence, explore)


async def record(c, activity, at, domain, strategy, performance, evidence):
    descriptor = activity["assessment"]
    # Matched replays are useful comparisons but are dependent evidence for development.
    independent = descriptor["condition"] != "untimed"
    effort = await c.fetchval("SELECT effort FROM assessment_episode WHERE activity_id=$1", activity["id"])
    inserted = await c.fetchval(
        """INSERT INTO strategy_attempt VALUES($1,$2,$3,$4,$5,$6,$7,$8)
        ON CONFLICT DO NOTHING RETURNING activity_id""",
        activity["id"], evidence, domain, strategy, condition(effort), performance, at, independent,
    )
    if not inserted or not independent:
        return
    count = await c.fetchval(
        "SELECT count(*) FROM strategy_attempt WHERE domain=$1 AND occurred_at<=$2 AND independent", domain, at,
    )
    if count < 3:
        return
    previous = await c.fetchval(
        """SELECT estimate FROM development_revision WHERE domain=$1 AND observed_at<$2
        ORDER BY observed_at DESC,activity_id DESC LIMIT 1""", domain, at,
    )
    previous = 0.5 if previous is None else previous
    estimate = previous + 0.08 * (performance - previous)
    revision = await event(c, at, "development.competence_revised", str(activity["id"]),
                           actor="celine", parent_id=evidence, domain=domain)
    await c.execute("INSERT INTO development_revision VALUES($1,$2,$3,$4,$5,$6,$7)",
                    activity["id"], revision, domain, at, previous, estimate, count)
