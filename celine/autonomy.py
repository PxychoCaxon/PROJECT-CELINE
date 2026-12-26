"""Deterministic opportunity generation. Only the cognitive worker invokes models."""

from datetime import timedelta

from .db import schedule
from .media import PROVIDER_SWITCH, configured, enabled
from .mental_state import load
from .world import Slot
from . import visual_store

PLANNED_RECOVERY = "independent: recovery before reconsidering an investigation"


def recovery_value(needs):
    return (
        0.17 + 0.27 * needs["rest"] + 0.20 * (1 - needs["energy"])
        + 0.13 * (1 - needs["attention"]) + 0.12 * needs["load"]
    )


def investigation_value(needs, opportunity):
    return (
        0.24 + 0.20 * needs["curiosity"] + 0.15 * opportunity["weight"]
        + 0.23 * opportunity["goal"] - 0.16 * needs["load"]
    )


def compare_opportunities(routine, at, needs, opportunity, practice, concerns, drawing):
    """Compare feasible activities using ordinal value and effort estimates."""
    candidates = {
        "routine": (routine, 0.35),
        "recovery": (
            Slot("rest", at, routine.end, "independent: recovering attention"),
            recovery_value(needs),
        ),
    }
    if opportunity:
        candidates["investigation"] = (
            Slot("read", at, routine.end, "independent: " + opportunity["topic"][:100]),
            investigation_value(needs, opportunity),
        )
    if practice and needs["energy"] > 0.55 and needs["rest"] < 0.6 and needs["load"] < 0.65:
        candidates["practice"] = (
            Slot("exercise", at, routine.end, "independent: exercise practice"),
            0.29 + 0.34 * practice["priority"] + 0.11 * needs["energy"] - 0.10 * needs["rest"],
        )
    if concerns and routine.kind != "rest" and needs["load"] < 0.5:
        candidates["reflection"] = (
            Slot("review", at, routine.end, "independent: revisiting an open concern"),
            0.31 + 0.23 * needs["curiosity"] - 0.20 * needs["load"],
        )
    if drawing:
        candidates["synthesis"] = (
            drawing, 0.39 + 0.18 * needs["curiosity"] - 0.08 * needs["load"],
        )
    scores = {
        name: round(utility - (0.04 if slot.kind != routine.kind else 0), 4)
        for name, (slot, utility) in candidates.items()
    }
    selected = max(scores, key=scores.get)
    slot = candidates[selected][0]
    comparison = {"selected": selected, "scores": scores}
    if selected == "recovery" and opportunity and opportunity["goal"]:
        window = routine.end - at
        # Compare spending the whole feasible window on recovery with recovering,
        # then re-evaluating the investigation at the midpoint.
        if window >= timedelta(minutes=40):
            midpoint = at + window / 2
            projected = advance_needs(needs, "rest", (window / 2).total_seconds())
            follow_on = investigation_value(projected, opportunity) - 0.04
            if (
                projected["attention"] >= 0.22 and projected["energy"] >= 0.15
                and follow_on > recovery_value(projected)
            ):
                comparison["plan"] = ["rest", "reconsider investigation"]
                comparison["reconsider_at"] = midpoint.isoformat()
                return Slot(slot.kind, slot.start, midpoint, PLANNED_RECOVERY, comparison)
    return Slot(slot.kind, slot.start, slot.end, slot.reason, comparison)


async def discretionary(c, world, routine, at):
    if not world.cfg.get("optional_models") or routine.kind not in (
        "read",
        "rest",
        "review",
    ):
        return routine
    ongoing = await c.fetchrow(
        """SELECT * FROM activity WHERE status='active' AND starts<=$1 AND ends>$1
        AND reason LIKE 'independent:%' AND (kind<>'draw' OR $2)""",
        at,
        visual_store.enabled(world.cfg) and world.cfg.get("visual_autonomous", False),
    )
    if ongoing:
        return Slot(
            ongoing["kind"], at, min(routine.end, ongoing["ends"]), ongoing["reason"]
        )
    opportunity = await c.fetchrow(
        """SELECT m.topic,coalesce(i.weight,.4) AS weight,
        EXISTS(SELECT FROM research_question q WHERE q.topic=m.topic AND q.status='open'
            AND q.updated >= $1::timestamptz - interval '14 days') AS goal
        FROM media_item m LEFT JOIN interest i ON i.topic=m.topic
        WHERE (m.examined IS NULL OR m.saved_for<=$1) AND m.provider=ANY($2::text[])
        AND NOT EXISTS(SELECT FROM media_encounter e WHERE e.item=m.key AND e.at>$3)
        ORDER BY goal DESC,weight DESC,m.discovered DESC LIMIT 1""",
        at,
        [provider for provider in PROVIDER_SWITCH if enabled(world.cfg, provider)],
        at - timedelta(hours=world.cfg["topic_cooldown_hours"]),
    )
    needs = await c.fetchval("SELECT needs FROM world")
    if needs["attention"] < 0.22 or needs["energy"] < 0.15:
        return Slot("rest", at, routine.end, "independent: recovering attention")
    practice = await c.fetchrow(
        """SELECT i.id,i.priority FROM intention i JOIN goal g ON g.id=i.goal_id
        WHERE i.kind='PURSUE_GOAL' AND g.kind='IMPROVE' AND g.status='ACTIVE'
        AND i.status IN ('PENDING','DEFERRED','EXECUTING') AND i.earliest_at<=$1 AND i.expires_at>$1
        ORDER BY i.priority DESC,i.id LIMIT 1""",
        at,
    )
    if world.cfg.get("compare_discretionary"):
        _, subjective = await load(c, at)
        drawing = await visual_store.drawing_slot(c, world, routine, at, needs)
        slot = compare_opportunities(routine, at, needs, opportunity, practice,
                                     subjective.get("concerns"), drawing)
        if slot.comparison["selected"] == "practice":
            await c.execute(
                """UPDATE intention SET status='EXECUTING',updated_at=$2,last_reason='practice_started'
                WHERE id=$1 AND status!='EXECUTING'""",
                practice["id"], at,
            )
        return slot
    if (
        practice
        and needs["energy"] > 0.55
        and needs["rest"] < 0.6
        and needs["load"] < 0.65
    ):
        await c.execute(
            "UPDATE intention SET status='EXECUTING',updated_at=$2,last_reason='practice_started' WHERE id=$1 AND status!='EXECUTING'",
            practice["id"],
            at,
        )
        return Slot("exercise", at, routine.end, "independent: exercise practice")
    _, subjective = await load(c, at)
    if not (opportunity and opportunity["goal"] and needs["curiosity"] > 0.65):
        drawing = await visual_store.drawing_slot(c, world, routine, at, needs)
        if drawing:
            return drawing
    if (
        subjective.get("concerns")
        and routine.kind in ("read", "review")
        and not (opportunity and opportunity["goal"])
        and needs["curiosity"] > needs["rest"]
        and needs["load"] < 0.5
    ):
        return Slot(
            "review", at, routine.end, "independent: revisiting an open concern"
        )
    if not opportunity:
        return routine
    reading = (
        0.30 * 0.5
        + 0.20 * opportunity["goal"]
        + 0.15 * opportunity["weight"]
        + 0.15 * needs["curiosity"]
        + 0.10 * needs["attention"]
        + 0.10 * (routine.kind != "read")
        - 0.18 * needs["load"]
    )
    resting = (
        0.30 * 0.5
        + 0.20 * needs["rest"]
        + 0.15 * (1 - needs["energy"])
        + 0.15 * needs["load"]
        + 0.10 * (1 - needs["attention"])
        + 0.10 * (routine.kind != "rest")
    )
    if needs["attention"] < 0.22 or needs["energy"] < 0.15 or resting > reading:
        return Slot("rest", at, routine.end, "independent: recovering attention")
    return Slot("read", at, routine.end, "independent: " + opportunity["topic"][:100])


def advance_needs(needs, kind, seconds):
    resting = kind in ("sleep", "rest", "meal")
    demanding = kind in ("talk", "session", "check", "review", "draw")
    rates = {
        "energy": 0.12 if resting else -0.045,
        "attention": 0.14 if resting else -0.09 if demanding else -0.035,
        "rest": -0.15 if resting else 0.045,
        "curiosity": -0.06 if kind in ("read", "review", "draw") else 0.018,
        "social": -0.09 if kind == "talk" else 0.015,
        "load": 0.09 if demanding else -0.07,
    }
    return {k: max(0, min(1, needs[k] + v * seconds / 3600)) for k, v in rates.items()}


async def opportunities(c, world, activity, begin, now, cause):
    cfg = world.cfg
    local = begin.astimezone(world.zone).date()
    if activity["kind"] == "sleep" and cfg.get("reflection") and cfg.get("retention"):
        day = local - timedelta(days=1)
        await schedule(
            c, begin, "reflection.run", "reflect:" + str(day), {"day": str(day)}, cause
        )
    if (
        not begin <= now < activity["ends"]
        or activity["kind"] not in ("read", "rest")
        or activity["reason"] == PLANNED_RECOVERY
    ):
        return
    needs = await c.fetchval("SELECT needs FROM world")
    if (
        needs["attention"] < 0.22
        or needs["energy"] < 0.15
        or not cfg.get("optional_models")
    ):
        return
    providers = [p for p in PROVIDER_SWITCH if enabled(cfg, p) and configured(p)]
    if "rss" in providers and not await c.fetchval(
        "SELECT EXISTS(SELECT FROM media_item WHERE provider='rss' AND (examined IS NULL OR saved_for<=$1))",
        now,
    ):
        providers.remove("rss")
    unavailable = await c.fetch(
        """SELECT provider FROM media_provider_health WHERE retry_at>$1
        AND status IN ('UNAVAILABLE','RATE_LIMITED','NOT_CONFIGURED')""", now,
    )
    blocked = {row["provider"] for row in unavailable}
    start = world.day(local)[0].start
    choices = []
    for provider in providers:
        if provider in blocked:
            continue
        count = await c.fetchval(
            "SELECT count(*) FROM event WHERE kind=$1 AND at>=$2",
            provider + ".read",
            start,
        )
        if count < cfg[provider + "_sessions"]:
            choices.append((count, provider))
    if choices:
        _, provider = min(choices)
        await schedule(
            c,
            now,
            provider + ".read",
            f"{provider}:{activity['id']}",
            {"activity": activity["id"]},
            cause,
        )


async def poll_opportunities(c, world, at):
    cfg = world.cfg
    await c.execute(
        """UPDATE goal g SET status='ABANDONED' FROM assessment_followup f
        WHERE g.id=f.goal_id AND g.status='ACTIVE' AND f.completed_by IS NULL
        AND f.requested_at < $1::timestamptz - interval '7 days'""",
        at,
    )
    await c.execute(
        """WITH stale AS (UPDATE intention SET status='EXPIRED',updated_at=$1,last_reason='expired'
        WHERE author IS NULL AND expires_at<=$1 AND status IN ('PENDING','EXECUTING','DEFERRED') RETURNING goal_id)
        UPDATE goal SET status='SUSPENDED' WHERE id IN (SELECT goal_id FROM stale) AND status='ACTIVE'""",
        at,
    )
    if cfg.get("optional_models") and cfg.get("review_interval_minutes"):
        goal = await c.fetchrow(
            """SELECT g.id,g.progress,g.origin,g.review_at FROM goal g JOIN research_question q ON q.id=g.question_id
            WHERE g.status='ACTIVE' AND q.status='open' AND g.review_at<=$1 AND EXISTS(
            SELECT FROM activity WHERE status='active' AND kind IN ('read','rest','review') AND reason<>$2)
            ORDER BY g.priority DESC,g.review_at LIMIT 1""",
            at,
            PLANNED_RECOVERY,
        )
        if goal:
            await c.execute(
                "UPDATE goal SET review_at=$2 WHERE id=$1",
                goal["id"],
                at + timedelta(minutes=cfg["review_interval_minutes"]),
            )
            latest = await c.fetchval("SELECT max(discovered) FROM media_item")
            needs = await c.fetchval("SELECT needs FROM world")
            if min(needs["energy"], needs["attention"]) >= 0.22:
                signature = f"review:{goal['id']}:{goal['progress']}:{latest}:{at.astimezone(world.zone).date()}"
                await schedule(
                    c,
                    at,
                    "goal.review",
                    signature,
                    {"goal": goal["id"]},
                    goal["origin"],
                )
    await poll_feeds(c, world, at)


async def poll_feeds(c, world, at):
    cfg = world.cfg
    if cfg.get("rss_reading"):
        for feed in cfg["feeds"]:
            interval = feed.get("hours", cfg["rss_poll_hours"]) * 3600
            bucket = int(at.timestamp() // interval)
            await schedule(
                c, at, "rss.poll", f"feed:{feed['id']}:{bucket}", {"feed": feed["id"]}
            )
