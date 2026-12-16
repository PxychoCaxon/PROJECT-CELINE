"""Bounded fictional review policies and resource-backed future opportunities."""

from datetime import timedelta

from .db import event
from .observation import OFFER_RELIABILITY, belief, publish, revise, view

SCIENTIST = "scientific_reviewer"
OPERATIONS = "operations_reviewer"


def rank(actor, evidence, protocol, capacity):
    gap = 1 - evidence["performance"]
    continuity = 0.2 + 0.05 * (evidence.get("expected_validity", 0.5) - 0.5)
    if actor == SCIENTIST:
        candidates = {"retain_protocol": continuity, "propose_trial": gap * protocol["validity_weight"] - 0.1}
    elif actor == OPERATIONS:
        candidates = {"retain_protocol": continuity, "defer_trial": 0.1}
        if evidence["proposal"] and capacity >= protocol["capacity_cost"]:
            candidates["allocate_trial"] = 1.5 * gap - protocol["comparability_weight"] - 0.1
    else:
        raise ValueError("unknown reviewer")
    return candidates, max(sorted(candidates), key=candidates.get)


async def review(c, world, activity, at, domain, performance, evidence):
    key = str(activity["id"])
    day = at.astimezone(world.zone).date()
    protocol = await c.fetchrow("SELECT * FROM research_protocol WHERE domain=$1", domain)
    await c.execute(
        "INSERT INTO institutional_budget(day,capacity) VALUES($1,$2) ON CONFLICT DO NOTHING",
        day, world.cfg.get("institution_daily_capacity", 2),
    )
    capacity = await c.fetchval("SELECT capacity FROM institutional_budget WHERE day=$1 FOR UPDATE", day)
    proposal = None
    for actor in (SCIENTIST, OPERATIONS):
        if await c.fetchval("SELECT origin FROM institutional_review WHERE assessment=$1 AND actor=$2",
                            activity["id"], actor):
            return
        await publish(c, actor, evidence, key, "protocol_result", at, {"performance": performance})
        await revise(c, actor, "usable_results:" + domain, at, evidence, performance)
        if proposal and actor == OPERATIONS:
            await publish(c, actor, proposal, key, "trial_proposal", at, {"domain": domain})
        observations = await view(c, actor, key, at)
        permitted = {
            "performance": next(o["content"]["performance"] for o in observations if o["kind"] == "protocol_result"),
            "proposal": any(o["kind"] == "trial_proposal" for o in observations),
            "expected_validity": await belief(c, actor, "usable_results:" + domain, at),
        }
        candidates, selected = rank(actor, permitted, protocol, capacity)
        origin = await event(c, at, "institution.reviewed", key, actor=actor, parent_id=proposal or evidence)
        await c.execute(
            "INSERT INTO institutional_review VALUES($1,$2,$3,$4,$5)",
            activity["id"], actor, origin, candidates, selected,
        )
        if selected == "propose_trial":
            proposal = origin
    if selected != "allocate_trial":
        return
    remaining = await c.fetchval(
        """UPDATE institutional_budget SET capacity=capacity-$2 WHERE day=$1 AND capacity>=$2
        RETURNING capacity""", day, protocol["capacity_cost"],
    )
    if remaining is None:
        raise RuntimeError("institutional capacity changed during review")
    available = at + timedelta(minutes=1)
    await c.execute(
        """INSERT INTO institutional_offer(assessment,origin,domain,available_at,expires_at)
        VALUES($1,$2,$3,$4,$5)""",
        activity["id"], origin, domain, available, available + timedelta(days=3),
    )
    await publish(c, "celine", origin, "institution", "trial_offer", at,
                  {"domain": domain, "condition": "extended observation"})


async def expire(c, at):
    expired = await c.fetch(
        """SELECT id,origin,domain FROM institutional_offer WHERE expires_at<=$1
        AND consumed_by IS NULL AND expired_origin IS NULL ORDER BY expires_at,id FOR UPDATE""", at,
    )
    for offer in expired:
        source = await event(c, at, "institution.trial_expired", str(offer["id"]), parent_id=offer["origin"])
        await c.execute("UPDATE institutional_offer SET expired_origin=$2 WHERE id=$1", offer["id"], source)
        await publish(c, "celine", source, "institution", "trial_expired", at, {"domain": offer["domain"]})
        await revise(c, "celine", OFFER_RELIABILITY, at, source, 0)


async def reserve(c, activity):
    at = activity["starts"]
    offer = await c.fetchrow(
        """SELECT id,origin,domain FROM institutional_offer
        WHERE available_at<=$1 AND expires_at>$1 AND consumed_by IS NULL
        ORDER BY available_at,id LIMIT 1 FOR UPDATE""", at,
    )
    if offer is None:
        return None
    origin = await event(c, at, "institution.trial_started", str(activity["id"]), parent_id=offer["origin"])
    await c.execute(
        "UPDATE institutional_offer SET consumed_by=$2,consumed_origin=$3 WHERE id=$1",
        offer["id"], activity["id"], origin,
    )
    await publish(c, "celine", origin, "institution", "trial_started", at, {"domain": offer["domain"]})
    await revise(c, "celine", OFFER_RELIABILITY, at, origin, 1)
    return offer["domain"]
