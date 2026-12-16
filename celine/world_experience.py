"""Stateful, deterministic measurements for completed research activities."""

import math

from .db import event, schedule
from . import assessment, goals, institution, trial_learning

PROTOCOLS = {
    "attention": {
        "task": "Count changes in a stream of tones while an irrelevant light pulses.",
        "approach": "Track transitions instead of counting individual tones.",
        "uncertainty": "A missed transition could reflect distraction or sequence length.",
    },
    "reasoning": {
        "task": "Distinguish rules consistent with the examples from rules that predict a held-out case.",
        "approach": "Look for a counterexample to each candidate rule.",
        "uncertainty": "Several rules can fit a small set of examples.",
    },
    "uncertainty": {
        "task": "Rank samples by confidence after partial observations from two instruments.",
        "approach": "Set aside samples on which the instruments disagree.",
        "uncertainty": "Agreement may reflect a shared measurement error.",
    },
}


async def request_followup(c, world, exp, judgment, at):
    domain = exp["facts"].get("domain")
    question = judgment["unresolved_question"]
    if (
        domain not in PROTOCOLS
        or exp["facts"].get("condition") != "timed"
        or not question
        or judgment["preferred_action"] not in ("CONTINUE_READING", "SAVE_FOR_LATER")
    ):
        return
    active = await c.fetchval(
        """SELECT EXISTS(SELECT FROM assessment_followup WHERE domain=$1
        AND completed_by IS NULL AND requested_at >= $2::timestamptz - interval '7 days')""",
        domain,
        at,
    )
    if active:
        return
    goal = await goals.create(
        c,
        world,
        at,
        exp["origin"],
        "EXPLORE",
        question,
        judgment["interpretation"],
        judgment["significance"],
        {"assessment_domain": domain, "requires": "matched follow-up"},
    )
    if goal:
        await c.execute(
            """INSERT INTO assessment_followup(origin,domain,question,requested_at,goal_id)
            VALUES($1,$2,$3,$4,$5) ON CONFLICT DO NOTHING""",
            exp["origin"],
            domain,
            question,
            at,
            goal,
        )


def clamp(value):
    return max(0.0, min(1.0, value))


def scenario(world, start, domain):
    rng = world.rng(f"assessment-stimuli:{domain}:{start.isoformat()}")
    if domain == "attention":
        tones = rng.choices(["low", "high"], k=10)
        return {"tones": tones, "irrelevant_light_at": rng.sample(list(range(1, 10)), 3)}
    if domain == "reasoning":
        offset = rng.randrange(2, 10)
        return {
            "examples": [[n, 2 * n + offset] for n in (1, 2, 3)],
            "rules": [f"2*n + {offset}", f"2*n + {offset} + (n-1)*(n-2)*(n-3)"],
            "held_out": [4, 8 + offset + rng.choice((0, 6))],
        }
    return {"sample": "faint signal", "instrument_readings": ["weak positive", "negative"],
            "disclosed": "The instruments may share a calibration reference."}


async def prepare(c, world, activity, origin=None):
    start = activity["starts"]
    followup = await c.fetchrow(
        """SELECT f.origin,f.domain,f.goal_id,(x.facts->>'difficulty')::real AS difficulty,
        (x.outcome->>'performance')::real AS performance,x.facts->'stimulus' AS stimulus,
        x.activity_id,x.outcome->'episode'->>'strategy' AS strategy
        FROM assessment_followup f JOIN experience x ON x.origin=f.origin
        JOIN goal g ON g.id=f.goal_id AND g.status='ACTIVE'
        WHERE f.completed_by IS NULL AND f.requested_at < $1
        AND f.requested_at >= $1::timestamptz - interval '7 days'
        ORDER BY f.requested_at,f.origin LIMIT 1""",
        start,
    )
    rng = world.rng(f"measurement:session:{start.isoformat()}")
    domain = rng.choice(tuple(PROTOCOLS))
    difficulty = rng.uniform(0.25, 0.8)
    if followup:
        domain, difficulty = followup["domain"], followup["difficulty"]
    descriptor = {
        "domain": domain, "difficulty": difficulty,
        "followup": dict(followup) if followup else None,
    }
    if world.cfg.get("causal_assessments") and origin is not None:
        await institution.expire(c, start)
        matched = None
        if followup:
            hidden = await c.fetchval(
                "SELECT hidden FROM assessment_episode WHERE activity_id=$1 AND status='consolidated'",
                followup["activity_id"],
            )
            if hidden is not None:
                matched = (followup["stimulus"], hidden)
        descriptor["condition"] = "untimed" if matched else "timed"
        if matched is None:
            descriptor["followup"] = None
            offered = await institution.reserve(c, activity)
            if offered:
                descriptor.update(domain=offered, condition="extended")
        descriptor["stimulus"] = await assessment.start(c, world, activity, descriptor, origin, matched)
    else:
        descriptor["stimulus"] = (
            followup["stimulus"] if followup and followup["stimulus"] else scenario(world, start, domain)
        )
    return descriptor


def resolve_scenario(domain, stimulus, performance):
    if domain == "attention":
        tones = stimulus["tones"]
        transitions = [i for i, (a, b) in enumerate(zip(tones, tones[1:]), 1) if a != b]
        missed = [i for i in transitions if i in stimulus["irrelevant_light_at"]][:int((1 - performance) * 3)]
        return {"reported_transitions": [i for i in transitions if i not in missed],
                "actual_transitions": transitions, "missed": missed}
    if domain == "reasoning":
        n, observed = stimulus["held_out"]
        offset = stimulus["examples"][0][1] - 2
        prediction = 2 * n + offset
        return {"initial_rule": stimulus["rules"][0], "predicted": prediction,
                "observed": observed, "initial_rule_supported": prediction == observed,
                "rule_supported_by_held_out_case": stimulus["rules"][int(prediction != observed)]}
    return {"judgment": "withheld" if performance >= 0.55 else "tentative positive",
            "verified_result": None, "missing_evidence": "Independent calibration or a repeat reading."}


def measure(world, activity, at, needs, previous, followup=None):
    minutes = (at - activity["starts"]).total_seconds() / 60
    kind = activity["kind"]
    rng = world.rng(f"measurement:{kind}:{activity['starts'].isoformat()}")
    variation = world.cfg["measurement_variation"]
    prior = previous["outcome"] if previous else {}
    hours = (at - previous["occurred_at"]).total_seconds() / 3600 if previous else 48
    facts = {
        "minutes": round(minutes, 2),
        "energy": needs["energy"],
        "attention": needs["attention"],
    }
    if kind == "exercise":
        fatigue = prior.get("fatigue", 0) * math.exp(-hours / 18)
        load = clamp(minutes / 90)
        recovery = 1 - fatigue
        value = clamp(
            0.35 * recovery
            + 0.4 * needs["energy"]
            + 0.25 * prior.get("performance", 0.5)
            - 0.12 * load
            + rng.uniform(-variation, variation)
        )
        outcome = dict(
            load=load,
            recovery=recovery,
            fatigue=clamp(fatigue + load * 0.65),
            performance=value,
        )
    else:
        domain = rng.choice(("attention", "reasoning", "uncertainty"))
        difficulty = rng.uniform(0.25, 0.8)
        episode = activity.get("assessment")
        if episode:
            domain, difficulty = episode["domain"], episode["difficulty"]
        if followup:
            domain = followup["domain"]
            difficulty = followup["difficulty"]
        baseline = prior.get("domain_scores", {}).get(domain, 0.5)
        value = clamp(
            0.35 * needs["attention"]
            + 0.2 * needs["energy"]
            + 0.35 * baseline
            + 0.1 * (1 - needs["load"])
            + 0.22 * (0.5 - difficulty)
            + (0.04 if followup else 0)
            + rng.uniform(-variation, variation)
        )
        facts.update(
            domain=domain,
            difficulty=difficulty,
            previous_score=baseline,
            protocol=f"containment-assessment-v2:{domain}",
            condition="untimed" if followup else "timed",
            stimulus=episode["stimulus"] if episode else scenario(world, activity["starts"], domain),
            **PROTOCOLS[domain],
        )
        outcome = dict(
            performance=value,
            domain_scores={**prior.get("domain_scores", {}), domain: value},
            episode=resolve_scenario(domain, facts["stimulus"], value),
        )
        if followup:
            facts["comparison_origin"] = followup["origin"]
            outcome["compared_with"] = followup["performance"]
            outcome["comparison_delta"] = value - followup["performance"]
    change = value - facts.get("previous_score", prior.get("performance", 0.5))
    outcome["change"] = change
    return facts, outcome, clamp(abs(change) * 3 + 0.2 * (1 - needs["energy"]))


async def completed(c, world, activity, at, origin, present):
    if (
        activity["kind"] not in ("exercise", "session")
        or "sharing_weights" not in world.cfg
    ):
        return
    previous = await c.fetchrow(
        "SELECT outcome,occurred_at FROM experience WHERE kind=$1 AND occurred_at<$2 ORDER BY occurred_at DESC LIMIT 1",
        activity["kind"],
        at,
    )
    needs = await c.fetchval("SELECT needs FROM world")
    followup = None
    evaluated = None
    if activity["kind"] == "session":
        episode = activity["assessment"] or await prepare(c, world, activity)
        followup = episode["followup"]
        activity = {**activity, "assessment": episode}
        if "condition" in episode:
            evaluated = await assessment.finish(c, activity, at)
            if evaluated is None:
                return
    if evaluated:
        evidence, feedback = evaluated
        domain = episode["domain"]
        scores = previous["outcome"].get("domain_scores", {}) if previous else {}
        baseline = scores.get(domain, 0.5)
        value = feedback["performance"]
        facts = {
            "minutes": round((at - activity["starts"]).total_seconds() / 60, 2),
            "energy": needs["energy"], "attention": needs["attention"],
            "domain": domain, "difficulty": episode["difficulty"], "previous_score": baseline,
            "protocol": f"containment-assessment-v3:{domain}", "condition": episode["condition"],
            "stimulus": episode["stimulus"], **PROTOCOLS[domain],
        }
        outcome = {"performance": value, "domain_scores": {**scores, domain: value},
                   "episode": feedback, "change": value - baseline}
        significance = clamp(abs(value - baseline) * 3 + 0.2 * (1 - needs["energy"]))
        if followup:
            facts["comparison_origin"] = followup["origin"]
            facts["comparison_strategy"] = followup["strategy"]
            outcome.update(compared_with=followup["performance"],
                           comparison_delta=value - followup["performance"])
    else:
        evidence = origin
        facts, outcome, significance = measure(world, activity, at, needs, previous, followup)
    key = "activity:" + str(activity["id"])
    eid = await c.fetchval(
        """INSERT INTO experience(identity,origin,activity_id,kind,occurred_at,facts,outcome,significance,evidence_refs)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9) ON CONFLICT(identity) DO NOTHING RETURNING id""",
        key,
        origin,
        activity["id"],
        activity["kind"],
        at,
        facts,
        outcome,
        significance,
        [origin, evidence] if evaluated else [origin],
    )
    if eid and evaluated:
        appraised = await event(c, at, "assessment.appraised", key, actor="celine", parent_id=evidence)
        consolidated = await event(c, at, "assessment.consolidated", key, actor="celine", parent_id=appraised)
        await c.execute(
            "UPDATE assessment_episode SET status='consolidated',last_event=$2 WHERE activity_id=$1",
            activity["id"], consolidated,
        )
        await institution.review(c, world, activity, at, domain, value, evidence)
        await trial_learning.record(c, activity, at, domain, feedback["strategy"], value, evidence)
    if eid and followup:
        await c.execute(
            "UPDATE assessment_followup SET completed_by=$2 WHERE origin=$1",
            followup["origin"],
            origin,
        )
        await goals.progress(c, followup["goal_id"], origin, at, complete=True)
    if eid and activity["kind"] == "exercise":
        for goal in await c.fetch(
            "SELECT id,criteria FROM goal WHERE kind='IMPROVE' AND status='ACTIVE' AND created_at<$1",
            at,
        ):
            complete = outcome["performance"] >= goal["criteria"]["performance"]
            await goals.progress(c, goal["id"], origin, at, complete=complete)
            await c.execute(
                """UPDATE intention SET status=$2,last_reason='practice_measured',updated_at=$3,
                earliest_at=$3::timestamptz+interval '12 hours',attempts=attempts+1
                WHERE goal_id=$1 AND kind='PURSUE_GOAL' AND status IN ('PENDING','DEFERRED','EXECUTING')""",
                goal["id"],
                "FULFILLED" if complete else "DEFERRED",
                at,
            )
    retrospective = (present - at).total_seconds() >= 900
    if (
        eid
        and (followup or significance >= world.cfg["experience_significance"])
        and world.cfg["optional_models"]
        and (not retrospective or evaluated)
    ):
        await schedule(
            c,
            at,
            "experience.interpret",
            "interpret:" + key,
            {"experience": eid, "retrospective": retrospective},
            origin,
        )
