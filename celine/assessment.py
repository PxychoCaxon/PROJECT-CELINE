"""Observable trials, bounded actions, and authoritative scoring."""

from .db import event
from . import trial_learning
from .observation import OFFER_RELIABILITY, belief, publish, view

ACTOR = "celine"
STRATEGIES = {
    "reasoning": ("test_rule", "withhold"),
    "attention": ("track_transitions", "partition_sequence"),
    "uncertainty": ("seek_measurement", "judge_initial_readings"),
}


def problem(world, start, domain, difficulty):
    rng = world.rng(f"trial:v1:{domain}:{start.isoformat()}")
    if domain == "reasoning":
        offset = rng.randrange(2, 10)
        nonlinear = rng.randrange(2)
        return (
            {"examples": [[n, 2 * n + offset] for n in (1, 2, 3)],
             "test_inputs": [1, 4], "prediction_input": 5,
             "candidate_rules": ["linear", "cubic adjustment (n-1)(n-2)(n-3)"]},
            {"test_values": {"1": 2 + offset, "4": 8 + offset + 6 * nonlinear},
             "answer": 10 + offset + 24 * nonlinear},
        )
    if domain == "attention":
        tones = rng.choices(["low", "high"], k=8 + round(6 * difficulty))
        distractors = sorted(rng.sample(range(1, len(tones)), 3))
        return (
            {"sequence_length": len(tones), "distractors": distractors},
            {"tones": tones, "transitions": [
                i for i in range(1, len(tones)) if tones[i] != tones[i - 1]
            ]},
        )
    positive = rng.randrange(2)
    rates = [0.70, 0.65, 0.90]
    readings = [positive if rng.random() < rate else 1 - positive for rate in rates]
    return (
        {"readings": readings[:2], "accuracy": rates[:2], "independent_test_accuracy": rates[2]},
        {"answer": positive, "independent_test": readings[2]},
    )


def observe_action(domain, stimulus, hidden, strategy, action, effort):
    """Validate before exposing anything or consuming effort."""
    if not isinstance(action, dict) or effort < 1 or strategy not in STRATEGIES[domain]:
        raise ValueError("observation unavailable")
    if domain == "reasoning" and set(action) == {"test"}:
        if type(action["test"]) is int and action["test"] in stimulus["test_inputs"]:
            return {"test": action["test"], "value": hidden["test_values"][str(action["test"])]}
    if domain == "attention" and set(action) == {"inspect"} and action["inspect"] is True:
        # A cheap scan misses distractor transitions under low effort. Partitioning
        # protects those transitions by spending effort on a shorter contiguous span.
        tones = list(hidden["tones"])
        if strategy == "partition_sequence" and effort < 3:
            tones = tones[:max(2, len(tones) * effort // 3)]
        elif effort < 3:
            for index in stimulus["distractors"][:3 - effort]:
                tones[index] = None
        return {"tones": tones}
    if domain == "uncertainty" and set(action) == {"measure"} and action["measure"] is True:
        return {"reading": hidden["independent_test"], "accuracy": stimulus["independent_test_accuracy"]}
    raise ValueError("invalid observation action")


def choose_action(domain, strategy, effort):
    if not effort:
        return None
    return {
        "reasoning": {"test": 4} if strategy == "test_rule" else None,
        "attention": {"inspect": True},
        "uncertainty": {"measure": True} if strategy == "seek_measurement" else None,
    }[domain]


def submit(domain, stimulus, observations):
    """Default policy. Its input is restricted to the observer's projection."""
    if domain == "reasoning":
        if not observations or observations[-1]["test"] != 4:
            return {"abstain": True}
        offset = stimulus["examples"][0][1] - 2
        nonlinear = observations[-1]["value"] != 8 + offset
        return {"prediction": 10 + offset + 24 * nonlinear}
    if domain == "attention":
        tones = observations[-1]["tones"] if observations else []
        return {"transitions": [
            i for i in range(1, len(tones))
            if None not in (tones[i - 1], tones[i]) and tones[i - 1] != tones[i]
        ]}
    odds = 1.0
    readings = zip(stimulus["readings"], stimulus["accuracy"], strict=True)
    for reading, accuracy in [*readings, *((o["reading"], o["accuracy"]) for o in observations)]:
        ratio = accuracy / (1 - accuracy)
        odds *= ratio if reading else 1 / ratio
    return {"probability": odds / (1 + odds)}


def evaluate(domain, hidden, submission, stimulus, observations=()):
    """Return feedback the protocol permits Celine to see."""
    if not isinstance(submission, dict):
        raise ValueError("invalid submission")
    if domain == "reasoning":
        if set(submission) == {"abstain"} and submission["abstain"] is True:
            decisive = any(item["test"] == 4 for item in observations)
            return {"performance": 0.15 if decisive else 0.5, "abstained": True}
        if set(submission) == {"prediction"} and type(submission["prediction"]) is int:
            return {"performance": float(submission["prediction"] == hidden["answer"])}
    elif domain == "attention":
        response = submission.get("transitions")
        if set(submission) == {"transitions"} and isinstance(response, list) and all(
            type(i) is int and 0 < i < stimulus["sequence_length"] for i in response
        ) and len(response) == len(set(response)):
            actual, reported = set(hidden["transitions"]), set(response)
            return {"performance": len(actual & reported) / len(actual | reported) if actual | reported else 1.0}
    else:
        if set(submission) == {"abstain"} and submission["abstain"] is True:
            p = submit(domain, stimulus, observations)["probability"]
            return {"performance": 0.7 if abs(p - 0.5) < 0.2 else 0.3, "abstained": True}
        p = submission.get("probability")
        if set(submission) == {"probability"} and type(p) in (int, float) and 0 <= p <= 1:
            return {"performance": 1 - (p - hidden["answer"]) ** 2}
    raise ValueError("invalid submission")


async def start(c, world, activity, descriptor, origin, matched=None):
    at, end = activity["starts"], activity["ends"]
    domain = descriptor["domain"]
    stimulus, hidden = matched or problem(world, at, domain, descriptor["difficulty"])
    needs = await c.fetchval("SELECT needs FROM world")
    effort = 1 + int(needs["attention"] >= 0.55) + int(needs["energy"] >= 0.65)
    effort += int(descriptor["condition"] in ("untimed", "extended"))
    key = str(activity["id"])
    generated = await event(c, at, "assessment.generated", key, parent_id=origin)
    presented = await event(c, at, "assessment.presented", key, parent_id=generated)
    await c.execute(
        """INSERT INTO assessment_episode(activity_id,domain,hidden,effort,decision_at,status,last_event)
        VALUES($1,$2,$3,$4,$5,'presented',$6)""",
        activity["id"], domain, hidden, effort, at + (end - at) / 2, presented,
    )
    await publish(c, ACTOR, presented, key, "stimulus", at, stimulus)
    return stimulus


async def act(c, world, activity, at):
    trial = await c.fetchrow(
        "SELECT * FROM assessment_episode WHERE activity_id=$1 FOR UPDATE", activity["id"],
    )
    if not trial or trial["status"] != "presented" or trial["decision_at"] > at:
        return
    key = str(activity["id"])
    projection = await view(c, ACTOR, key, at)
    stimulus = next(row["content"] for row in projection if row["kind"] == "stimulus")
    domain, effort = trial["domain"], trial["effort"]
    preferred = "partition_sequence" if domain == "attention" and effort == 2 else STRATEGIES[domain][0]
    strategies = STRATEGIES[domain] if domain != "reasoning" or not effort else ("test_rule",)
    trust = 0.5
    if domain == "uncertainty":
        trust = await belief(c, ACTOR, OFFER_RELIABILITY, at)
    strategy = await trial_learning.choose(c, world, activity, at, domain, effort, strategies, preferred, trust)
    selected = await event(c, at, "assessment.strategy_selected", key, actor=ACTOR,
                           parent_id=trial["last_event"], strategy=strategy, policy="deterministic_v1")
    await c.execute(
        """UPDATE assessment_episode SET status='strategy_selected',strategy=$2,last_event=$3
        WHERE activity_id=$1""", activity["id"], strategy, selected,
    )
    observations, parent, sequence = [], selected, 1
    action = choose_action(domain, strategy, effort)
    if action:
        observation = observe_action(domain, stimulus, trial["hidden"], strategy, action, effort)
        parent = await event(c, at, "assessment.observed", key, actor=ACTOR, parent_id=selected)
        cost = effort if domain == "attention" else 1
        await c.execute("INSERT INTO assessment_action VALUES($1,1,$2,$3,$4,$5)",
                        activity["id"], ACTOR, parent, action, cost)
        await publish(c, ACTOR, parent, key, "measurement", at, observation)
        observations = [row["content"] for row in await view(c, ACTOR, key, at)
                        if row["kind"] == "measurement"]
        sequence += 1
    submission = submit(domain, stimulus, observations)
    evaluation = evaluate(domain, trial["hidden"], submission, stimulus, observations)
    submitted = await event(c, at, "assessment.submitted", key, actor=ACTOR, parent_id=parent)
    await c.execute("INSERT INTO assessment_action VALUES($1,$2,$3,$4,$5,0)",
                    activity["id"], sequence, ACTOR, submitted, submission)
    await c.execute(
        """UPDATE assessment_episode SET status='submitted',submission=$2,evaluation=$3,last_event=$4
        WHERE activity_id=$1""", activity["id"], submission, evaluation, submitted,
    )


async def finish(c, activity, at, interrupted=False):
    trial = await c.fetchrow(
        "SELECT status,strategy,submission,evaluation,last_event FROM assessment_episode WHERE activity_id=$1",
        activity["id"],
    )
    if not trial or trial["status"] in ("consolidated", "interrupted", "expired"):
        return None
    key = str(activity["id"])
    if interrupted or trial["status"] != "submitted":
        status = "interrupted" if interrupted else "expired"
        origin = await event(c, at, "assessment." + status, key, parent_id=trial["last_event"])
        await c.execute("UPDATE assessment_episode SET status=$2,last_event=$3 WHERE activity_id=$1",
                        activity["id"], status, origin)
        return None
    origin = await event(c, at, "assessment.evaluated", key, parent_id=trial["last_event"])
    feedback = {**trial["evaluation"], "strategy": trial["strategy"], "submission": trial["submission"]}
    await publish(c, ACTOR, origin, key, "feedback", at, feedback)
    return origin, feedback
