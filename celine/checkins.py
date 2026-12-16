"""Score voluntary DM topics from sourced facts and observable exchanges."""

import math
import re
from datetime import timedelta

from . import goals
from .db import enqueue
from .intentions import form_social
from .world import DAY

PURPOSE = re.compile(
    r"\b(project|exam|interview|audition|deadline|tournament|concert|practi[cs]ing|learning|training|building|working on|preparing|rehearsing)\b",
    re.I,
)
CLOSED = re.compile(r"\b(finished|cancelled|canceled|dropped|quit|completed|over with)\b", re.I)
WARM = re.compile(r"\b(thanks|thank you|appreciate|glad|great to hear|enjoyed)\b", re.I)
DISTANCE = re.compile(r"\b(leave me alone|stop asking|too personal|don't ask|do not ask)\b", re.I)


def relationship(messages, replies, opportunities, at):
    observations = [
        (
            math.exp(-(at - m["at"]).total_seconds() / (86400 * 7)),
            int(bool(WARM.search(m["body"]))) - int(bool(DISTANCE.search(m["body"]))),
        )
        for m in messages
    ]
    warmth = (1 + sum(weight * (1 + signal) / 2 for weight, signal in observations)) / (
        2 + sum(w for w, _ in observations)
    )
    reciprocity = (1 + replies) / (2 + opportunities)
    return warmth, reciprocity


def topic_key(topic):
    words = re.findall(r"[^\W_]+", topic.casefold())
    return " ".join(
        sorted(set(w.rstrip("s") for w in words if w not in {"my", "the", "user", "a", "an"}))
    )


def related(left, right):
    a, b = set(left.split()), set(right.split())
    return bool(a and b and len(a & b) / min(len(a), len(b)) >= 0.75)


async def consider(c, world, at):
    cfg = world.cfg
    if (
        not cfg["proactive"]
        or not cfg.get("retention", True)
        or not cfg.get("personal_checkins", False)
    ):
        return
    candidates = await c.fetch(
        """SELECT m.*,i.guild,p.quiet_start,p.quiet_end FROM memory m
        JOIN inbound i ON i.id=m.source LEFT JOIN preference p ON p.author=m.author
        WHERE NOT m.superseded AND i.guild IS NULL AND coalesce(p.outreach,true)
        AND m.at BETWEEN $1 AND $2 AND NOT EXISTS(SELECT 1 FROM inbound recent
          WHERE recent.author=m.author AND recent.at>$2)
        AND NOT EXISTS(SELECT 1 FROM outbox o WHERE o.author=m.author AND o.reason!='webhook'
          AND (o.state IN ('pending','sending') OR o.sent_at>$2 OR
          (o.reason IN ('study','checkin') AND o.expires>$3)))
        AND NOT EXISTS(SELECT 1 FROM commitment k WHERE k.author=m.author AND k.status IN ('active','confirmed')
          AND k.starts<$4 AND k.ends>$5)
        ORDER BY m.at DESC,m.id DESC LIMIT 64""",
        at - 14 * DAY,
        at - timedelta(hours=18),
        at - timedelta(hours=cfg["checkin_cooldown_hours"]),
        at + DAY,
        at,
    )
    for m in candidates:
        key = topic_key(m["topic"])
        if (
            not key
            or not PURPOSE.search(m["fact"])
            or DISTANCE.search(m["fact"])
            or CLOSED.search(m["fact"])
        ):
            continue
        hours = (
            cfg["quiet_hours"] if m["quiet_start"] is None else (m["quiet_start"], m["quiet_end"])
        )
        if world.quiet(at, hours):
            continue
        used = await c.fetch(
            "SELECT x.topic,m.fact FROM checkin x JOIN memory m ON m.id=x.memory_id WHERE x.author=$1",
            m["author"],
        )
        if any(
            related(key, u["topic"]) or u["fact"].casefold() == m["fact"].casefold() for u in used
        ):
            continue
        recent = await c.fetch(
            """SELECT at,body FROM inbound WHERE author=$1 AND channel=$2 AND at>$3
                            ORDER BY at DESC LIMIT 32""",
            m["author"],
            m["channel"],
            at - 14 * DAY,
        )
        if any(DISTANCE.search(r["body"]) for r in recent):
            continue
        counts = await c.fetchrow(
            """SELECT count(*) AS n,count(*) FILTER(WHERE EXISTS(
            SELECT 1 FROM inbound i WHERE i.author=o.author AND i.channel=o.channel AND
            i.at BETWEEN o.sent_at AND o.sent_at+interval '24 hours')) AS answered
            FROM outbox o WHERE o.author=$1 AND o.channel=$2 AND o.reason IN ('checkin','study')
            AND o.state='sent' AND o.sent_at BETWEEN $3 AND $4""",
            m["author"],
            m["channel"],
            at - 30 * DAY,
            at - DAY,
        )
        if counts["n"] >= 2 and not counts["answered"]:
            continue
        warmth, reciprocity = relationship(recent, counts["answered"], counts["n"], at)
        freshness = math.exp(-(at - m["at"]).total_seconds() / (14 * 86400))
        score = 0.4 * m["confidence"] * freshness + 0.3 * warmth + 0.3 * reciprocity
        day = at.astimezone(world.zone).date()
        draw = world.rng(f"checkin:{m['author']}:{day}").random()
        if score < cfg["checkin_threshold"] or draw >= score * cfg["checkin_chance"]:
            continue
        intent = f"checkin:{m['id']}"
        hours = cfg.get("social_intention_hours", 24)
        iid = await form_social(
            c,
            m["origin"],
            "ASK_QUESTION",
            m,
            at,
            hours,
            score,
            "An earlier conversation left this project open.",
            {"memory": m["id"]},
        )
        goal = await goals.create(
            c,
            world,
            at,
            m["origin"],
            "SOCIAL",
            "Follow up on " + m["topic"],
            "The participant described an ongoing project.",
            score,
            {"requires": "delivered follow-up"},
            scope=(m["author"], m["channel"]),
        )
        if goal:
            await c.execute("UPDATE intention SET goal_id=$2 WHERE id=$1", iid, goal)
        await enqueue(c, intent, m, "checkin", str(m["id"]), at, at + timedelta(hours=hours))
        await c.execute(
            "UPDATE outbox SET intention_id=$2,origin=$3 WHERE id=$1", intent, iid, m["origin"]
        )
        await c.execute(
            "INSERT INTO checkin VALUES($1,$2,$3,$4,$5,$6)",
            intent,
            m["author"],
            key,
            m["id"],
            at,
            {
                "warmth": warmth,
                "reciprocity": reciprocity,
                "freshness": freshness,
                "score": score,
                "draw": draw,
            },
        )
        break
