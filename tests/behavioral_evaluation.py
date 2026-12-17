"""Run with python -m tests.behavioral_evaluation; requires a disposable celine_test DB."""

import argparse
import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
import json
from math import ceil
from pathlib import Path
import random

import aiohttp
from aiohttp import web

from celine.autonomy import poll_opportunities
from celine.engine import Engine
from celine.experience import store_item
from celine.language import Character, Language
from celine.inference import textual_bound
from celine import mental_state
from celine.workers import Workers
from tests.test_cognition import CognitivePipeline, FixtureModel


class EvaluationModel(FixtureModel):
    async def interpret(self, context, msg):
        return await self.gateway.interpret(context, msg)

    async def render(self, context, reason):
        return await self.gateway.render(context, reason)

    async def ask(self, instruction, data, *, task, **kwargs):
        async with self.gateway.meter(task):
            raw = await super().ask(instruction, data, task=task, **kwargs)
            if "title" in data and isinstance(data.get("source"), str):
                return dict(
                    claim=data["source"][:550],
                    evidence=data["source"][:550],
                    interpretation="The comparison is worth checking.",
                    uncertainty="The excerpt is brief.",
                    question="How were the conditions selected?",
                )
            if "observation" in data:
                raw.update(topic=data["source"][:80], fact=data["observation"]["claim"])
            if "passage" in data and "conditions" in data["passage"]:
                return {"answer_quote": ""}
            if "previously_examined" in data:
                title = data["source"]["title"]
                level = self.values[title]
                raw.update(
                    engagement=level,
                    desire_to_discuss=level,
                    significance=level,
                    preferred_action="SHARE"
                    if level > 0.76
                    else "CONTINUE_READING"
                    if level > 0.5
                    else "DO_NOTHING",
                )
            if "experience" in data.get("state", {}):
                candidate = data["opportunities"]["share"]
                return dict(
                    selected_candidate="share",
                    motivation=candidate["motivation"],
                    confidence=0.9,
                    evidence_refs=candidate["evidence_refs"],
                )
            if "canonical_observation" in data:
                observed = data["canonical_observation"]["outcome"]
                raw["preferred_action"] = (
                    "SHARE" if abs(observed["change"]) > 0.14 else "DO_NOTHING"
                )
            return raw


class MeterPool:
    def __init__(self, c):
        self.c = c

    @asynccontextmanager
    async def acquire(self):
        yield self.c

    async def execute(self, *args):
        return await self.c.execute(*args)


def ranges(samples):
    if not samples:
        return None
    values = sorted(samples)
    return {**{name: values[ceil(len(values) * q) - 1]
               for name, q in (("p50", .50), ("p95", .95), ("p99", .99))},
            "max": values[-1], "count": len(values)}


async def evaluate(seed, live=False, output=None, participant=True, institution_capacity=2, *, days=30, tokenizer=None):
    case = CognitivePipeline("test_discovery_shared_through_normal_dispatch")
    await case.asyncSetUp()
    runner = None
    input_bounds, token_counts = [], []
    try:
        async with aiohttp.ClientSession() as session:
            gateway = (
                Language.from_env(session, Character(), case.world)
                if live
                else Language(session, "", "fixture", Character(), case.world, 10)
            )
            gateway.pool = MeterPool(case.c)
            gateway.clock = lambda: case.t
            if live:
                await gateway.discover()
                case.model = gateway
            else:

                async def completion(req):
                    payload = await req.json()
                    messages = payload["messages"]
                    input_bounds.append(textual_bound(messages, gateway.resolve_route("wording"), 0).input)
                    if tokenizer:
                        token_counts.append(sum(len(tokenizer.encode_ordinary(row["content"])) for row in messages))
                    data = json.loads(messages[-1]["content"])
                    if "draft" in data:
                        content = "YES"
                    elif "reason_for_message" in data:
                        if data.get("discovery"):
                            content = "this comparison caught my attention."
                        elif data.get("selected_experience"):
                            content = "the change was interesting."
                        else:
                            content = "huh."
                    else:
                        content = json.dumps(
                            {
                                "action": "none",
                                "social": "REPLY",
                                "facts": [],
                                "cognition": {
                                    "interpretation": "The participant has offered another turn.",
                                    "motivation": "Acknowledge what they said.",
                                    "purpose": "Give a brief acknowledgment.",
                                    "points": ["Show that I heard them."],
                                    "length": "brief",
                                },
                            }
                        )
                    return web.json_response(
                        {
                            "model": "fixture",
                            "choices": [{"message": {"content": content}}],
                        }
                    )

                app = web.Application()
                app.router.add_post("/chat/completions", completion)
                runner = web.AppRunner(app)
                await runner.setup()
                await web.TCPSite(runner, "127.0.0.1", 0).start()
                gateway.base = f"http://127.0.0.1:{runner.addresses[0][1]}"
                case.model = EvaluationModel(case.world)
                case.model.values = {}
                case.model.gateway = gateway
            case.exp.model = case.model
            case.worker.language = case.model
            rng = random.Random(seed)
            case.world.cfg["seed"] = str(seed)
            case.world.cfg["institution_daily_capacity"] = institution_capacity
            case.world.cfg["feeds"] = [
                feed for feed in case.world.cfg["feeds"] if feed["id"] in ("evolution", "games")
            ]
            case.world.day.cache_clear()

            async def feed(url, *args, **kwargs):
                if day % 9 == 4:
                    raise TimeoutError()
                return b"<rss><channel></channel></rss>"

            case.public.get.side_effect = feed
            start = case.world.day(
                case.t.astimezone(case.world.zone).date() + timedelta(days=1)
            )[0].start
            topics = [
                "spectral lines",
                "migration timing",
                "counting arguments",
                "musical intervals",
                "pottery glazes",
                "memory interference",
            ]
            messages = [
                "hey",
                "i sorted some receipts today",
                "i think a repeated observation proves the rule. disagree?",
                "what were you wondering about last time?",
                "how did the assessment go?",
                "please leave me alone",
                "back now",
                "does that still look convincing?",
            ]
            for day in range(days):
                if day in (8, 19):
                    case.e = Engine(case.world, "test-card")
                    case.worker = Workers(
                        case.pool, case.e, case.model, case.transport, lambda: case.t
                    )
                    case.worker.experience = case.exp
                label = topics[rng.randrange(len(topics))]
                title = f"{label}, observation {day + 1}"
                await store_item(
                    case.c,
                    {
                        "key": f"rss:{seed}:{day}",
                        "provider": "rss",
                        "topic": label,
                        "title": title,
                        "url": f"https://example.org/research/{seed}/{day}",
                        "metadata": {
                            "coverage": "feed excerpt",
                            "body": f"The authors compare two measurements of {label} under different conditions.",
                        },
                    },
                    start + timedelta(days=day),
                )
                if not live:
                    case.model.values[title] = rng.random()
                for hour in (0, 10, 11, 14, 19):
                    case.t = start + timedelta(days=day, hours=hour)
                    await case.tick()
                    if (
                        hour == 14
                        and day not in range(6, 12)
                        and (day < 5 or rng.random() < 0.48)
                        and participant
                    ):
                        await case.receive(messages[day % len(messages)])
                        await case.process()
                    await poll_opportunities(case.c, case.world, case.t)
                    if not live:
                        case.model.down = day % 11 == 3 and hour == 10
                    for _ in range(12):
                        if not await case.exp.work(case.c):
                            break
                    for _ in range(12):
                        if not await mental_state.work(case.c, case.world, case.t):
                            break
                    if not live:
                        case.model.down = False
                    for _ in range(5):
                        if not await case.worker.outbox(case.c):
                            break
                # Visit an actual significant activity boundary while the process is online.
                slots = case.world.day(case.t.astimezone(case.world.zone).date())
                for slot in slots:
                    if slot.start > case.t and slot.kind in ("exercise", "session"):
                        case.t = slot.end
                        await case.tick()
                        await case.exp.work(case.c)
                        break
            c = case.c
            unsupported_links = await c.fetchval("""SELECT count(*) FROM outbox o JOIN intention i ON i.id=o.intention_id
                JOIN media_item m ON m.key=i.payload->>'item' WHERE o.state='sent' AND position(m.url IN o.body)=0""")
            blocking_reasons = {
                r["reason"]: r["n"]
                for r in await c.fetch("""SELECT reason,count(*) AS n
                FROM intention_transition WHERE status='DEFERRED' GROUP BY reason""")
            }

            async def groups(table, column):
                return {
                    r["label"]: r["n"]
                    for r in await c.fetch(
                        f"SELECT {column} AS label,count(*) AS n FROM {table} GROUP BY 1"
                    )
                }

            metrics = {
                "seed": seed,
                "days": days,
                "dialogue_input_byte_bounds": ranges(input_bounds),
                "dialogue_fixture_text_tokens": ranges(token_counts),
                "experiences": await groups("experience", "kind"),
                "significant_interpreted": await c.fetchval(
                    "SELECT count(*) FROM experience WHERE processed_at IS NOT NULL AND significance >= $1",
                    case.world.cfg["experience_significance"],
                ),
                "interpreted": await c.fetchval(
                    "SELECT count(*) FROM experience WHERE processed_at IS NOT NULL"
                ),
                "goals": await groups("goal", "status"),
                "goal_advancements": await c.fetchval(
                    "SELECT coalesce(sum(progress),0) FROM goal"
                ),
                "unsupported_source_links": unsupported_links,
                "deferral_reasons": blocking_reasons,
                "discoveries_private": await c.fetchval(
                    "SELECT count(*) FROM decision_trace WHERE task='discovery' AND selected<>'SHARE'"
                ),
                "private_actions": await c.fetchval(
                    "SELECT count(*) FROM experience WHERE kind IN ('rss','youtube')"
                ),
                "intentions_formed": await groups("intention", "kind"),
                "cognitive_actions": await groups("cognitive_transition", "action"),
                "linked_dialogue": await c.fetchval(
                    "SELECT count(*) FROM outbox WHERE state='sent' AND cognition_id IS NOT NULL"
                ),
                "transitions": await groups("intention_transition", "status"),
                "abstentions": {
                    r["reason"]: r["n"]
                    for r in await c.fetch(
                        "SELECT reason,count(*) AS n FROM decision_trace WHERE outcome='private' GROUP BY reason"
                    )
                },
                "deliveries": {
                    r["reason"]: r["n"]
                    for r in await c.fetch(
                        "SELECT reason,count(*) AS n FROM outbox WHERE state='sent' GROUP BY reason"
                    )
                },
                "duplicates": await c.fetchval(
                    "SELECT count(receipt)-count(DISTINCT receipt) FROM outbox WHERE state='sent'"
                ),
                "participant_present": participant,
                "institution_capacity": institution_capacity,
                "identity_hash": await c.fetchval("SELECT identity_hash FROM world WHERE id=1"),
                "assessment_episodes": await c.fetchval(
                    "SELECT count(*) FROM experience WHERE kind='session' AND facts ? 'stimulus'"
                ),
                "causal_assessments": await c.fetchval(
                    "SELECT count(*) FROM assessment_episode WHERE status='consolidated'"
                ),
                "applied_institutional_offers": await c.fetchval(
                    "SELECT count(*) FROM institutional_offer WHERE consumed_by IS NOT NULL"
                ),
                "strategy_attempts": await c.fetchval("SELECT count(*) FROM strategy_attempt"),
                "development_revisions": await c.fetchval("SELECT count(*) FROM development_revision"),
                "development_estimates": {
                    row["domain"]: round(row["estimate"], 4) for row in await c.fetch(
                        """SELECT DISTINCT ON (domain) domain,estimate FROM development_revision
                        ORDER BY domain,observed_at DESC,activity_id DESC"""
                    )
                },
                "research_threads": await c.fetchval("SELECT count(*) FROM research_question"),
                "research_evidence": await c.fetchval("SELECT count(*) FROM research_evidence"),
                "discovery_motives": await c.fetchval("SELECT count(*) FROM discovery_motivation"),
                "activity_changes": await c.fetchval(
                    "SELECT count(*) FROM event WHERE kind='interest.updated' AND (detail->>'change')::real<>0"
                ),
                "model_latency_ms": {
                    r["task"]: r["ms"] for r in await c.fetch(
                        "SELECT task,sum(milliseconds)::bigint AS ms FROM daily_usage GROUP BY task"
                    )
                },
                "model_calls": {
                    r["task"]: r["n"]
                    for r in await c.fetch(
                        "SELECT task,sum(calls)::int AS n FROM daily_usage GROUP BY task"
                    )
                },
                "autonomous_budget_exceeded": await c.fetchval(
                    "SELECT EXISTS(SELECT FROM daily_usage WHERE task IN ('experience','decision') GROUP BY day HAVING sum(calls)>$1)",
                    case.world.cfg["daily_autonomous_calls"],
                ),
            }
            limits = {
                "interaction": (
                    ["interpretation", "wording", "validation"],
                    "daily_interaction_calls",
                ),
                "optional": (
                    ["shared_reading", "embedding", "vision", "audio"],
                    "daily_optional_calls",
                ),
                "background": (["discovery", "reading"], "daily_background_calls"),
                "reflection": (["reflection"], "daily_reflection_calls"),
                "autonomous": (["experience", "decision"], "daily_autonomous_calls"),
            }
            metrics["budget_violations"] = {}
            for name, (tasks, limit) in limits.items():
                metrics["budget_violations"][name] = await c.fetchval(
                    """SELECT count(*) FROM (
                    SELECT day FROM daily_usage WHERE task=ANY($1::text[]) GROUP BY day HAVING sum(calls)>$2) over_budget""",
                    tasks,
                    case.world.cfg[limit],
                )
            assert not any(metrics["budget_violations"].values())
            assert not metrics["autonomous_budget_exceeded"]
            assert metrics["duplicates"] == 0 and unsupported_links == 0
            if output:
                output.mkdir(parents=True, exist_ok=True)
                for name, sql in {
                    "transcript": "SELECT at,'participant' AS role,body FROM inbound UNION ALL SELECT sent_at,'celine',body FROM outbox WHERE state='sent' ORDER BY 1",
                    "causes": "SELECT at,origin,selected,reason,preferred,components,outcome FROM decision_trace ORDER BY at,id",
                    "intentions": "SELECT t.at,i.origin,i.kind,t.status,t.reason FROM intention_transition t JOIN intention i ON i.id=t.intention_id ORDER BY t.id",
                }.items():
                    data = [dict(r) for r in await c.fetch(sql)]
                    (output / f"{seed}-{name}.json").write_text(
                        json.dumps(data, default=str, indent=2), encoding="utf8"
                    )
            print("EVALUATION " + json.dumps(metrics, sort_keys=True))
            return metrics
    finally:
        if runner:
            await runner.cleanup()
        await case.asyncTearDown()


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--seed", type=int, action="append")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--counterfactual", action="store_true")
    parser.add_argument("--institutional-counterfactual", action="store_true")
    parser.add_argument("--days", type=int, choices=(1, 7, 30), default=30)
    parser.add_argument("--tokenizer", help="optional tiktoken encoding for fixture messages")
    args = parser.parse_args()
    tokenizer = None
    if args.tokenizer:
        import tiktoken
        tokenizer = tiktoken.get_encoding(args.tokenizer)
    options = {"days": args.days, "tokenizer": tokenizer}
    for seed in args.seed or [17, 83]:
        if args.institutional_counterfactual:
            funded = await evaluate(seed, args.live, args.output, participant=False, **options)
            constrained = await evaluate(seed, args.live, args.output / "constrained" if args.output else None,
                                         participant=False, institution_capacity=0, **options)
            assert funded["identity_hash"] == constrained["identity_hash"]
            assert funded["applied_institutional_offers"] > constrained["applied_institutional_offers"] == 0
            continue
        present = await evaluate(seed, args.live, args.output, **options)
        if args.counterfactual:
            absent = await evaluate(seed, args.live, args.output / "absent" if args.output else None, participant=False, **options)
            assert absent["deliveries"] == {}
            if args.days != 30:
                continue
            assert absent["assessment_episodes"] > 0 and absent["private_actions"] > 0
            assert absent["causal_assessments"] > 0 and absent["strategy_attempts"] > 0
            assert absent["development_revisions"] > 0
            assert absent["research_threads"] > 0 and absent["activity_changes"] > 0
            assert absent["deliveries"] == {} and present["assessment_episodes"] > 0


if __name__ == "__main__":
    asyncio.run(main())
