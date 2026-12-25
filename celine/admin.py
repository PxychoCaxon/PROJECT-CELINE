"""Container-local diagnostics, smoke checks, and participant data erasure."""

import argparse
import asyncio
import json

import aiohttp

from .db import open_pool
from .language import Character, Language
from .knowledge import embedding_parts
from .world import World
from .vision import Vision
from .visual_store import Renderer, erase


async def run(args):
    pool = await open_pool()
    async with pool, pool.acquire() as c:
        if args.command == "media":
            if not 1 <= args.days <= 365:
                raise SystemExit("--days must be between 1 and 365")
            for name, sql in {
                "provider_capabilities": "SELECT * FROM media_provider_health ORDER BY provider",
                "feed_health": "SELECT * FROM feed_health ORDER BY source",
                "funnel": """WITH jobs AS (
                    SELECT * FROM event WHERE kind IN ('rss.poll','rss.read','youtube.read','web.read')
                    AND at>=now()-make_interval(days=>$1::integer)
                ), stages AS (
                    SELECT j.kind,'opportunity' AS stage,'opportunity_created' AS outcome FROM jobs j
                    UNION ALL SELECT j.kind,s.stage,s.outcome FROM jobs j JOIN media_stage s ON s.opportunity=j.id
                    WHERE s.stage<>'opportunity'
                    UNION ALL SELECT j.kind,'delivery',CASE
                        WHEN o.state='sent' THEN 'delivered'
                        WHEN o.state='uncertain' THEN 'delivery_uncertain'
                        WHEN o.error='wording_abandoned' THEN 'dialogue_validation_failed'
                        WHEN o.state='failed' THEN 'delivery_failed'
                        WHEN o.error='expired' THEN 'intention_expired'
                        WHEN o.state='expired' THEN 'delivery_cancelled'
                        WHEN o.error IS NOT NULL THEN 'delivery_deferred'
                        ELSE 'delivery_pending' END
                    FROM jobs j JOIN event e ON e.cause=j.id
                    JOIN intention i ON i.origin=e.id
                    JOIN outbox o ON o.intention_id=i.id WHERE i.kind='SHARE_DISCOVERY'
                ) SELECT kind,stage,outcome,count(*) FROM stages GROUP BY 1,2,3 ORDER BY 1,2,3""",
            }.items():
                params = (args.days,) if name == "funnel" else ()
                print(name, json.dumps([dict(row) for row in await c.fetch(sql, *params)], default=str))
            if args.opportunity:
                rows = await c.fetch(
                    """SELECT stage,at,outcome,detail FROM media_stage WHERE opportunity=$1
                    UNION ALL SELECT 'delivery',t.at,t.status,jsonb_build_object('reason',t.reason,'intention',i.id)
                    FROM event e JOIN intention i ON i.origin=e.id JOIN intention_transition t ON t.intention_id=i.id
                    WHERE e.cause=$1 AND i.kind='SHARE_DISCOVERY' ORDER BY at,stage""",
                    args.opportunity,
                )
                print("opportunity", json.dumps([dict(row) for row in rows], default=str))
            return
        if args.command == "forget":
            if not args.confirm or not args.author.isdecimal():
                raise SystemExit("provide a numeric author and --confirm")
            async with c.transaction():
                # Wait for in-flight interpretation and dispatch before erasing their source.
                for lock in (797003, 797004, 797005, 797012, 797014, 797016, 797017, 797018):
                    await c.execute("SELECT pg_advisory_xact_lock($1)", lock)
                await c.execute("SELECT id FROM world WHERE id=1 FOR UPDATE")
                await c.execute("UPDATE world SET replay_floor=now() WHERE id=1")
                await erase(c, args.author)
                await c.execute("DELETE FROM voice_call WHERE author=$1", args.author)
                await c.execute("DELETE FROM cognitive_event WHERE author=$1", args.author)
                await c.execute("DELETE FROM cognitive_state WHERE author=$1", args.author)
                await c.execute("DELETE FROM decision_trace WHERE author=$1", args.author)
                await c.execute("DELETE FROM goal WHERE author=$1", args.author)
                await c.execute("DELETE FROM experience WHERE author=$1", args.author)
                await c.execute("DELETE FROM intention WHERE author=$1", args.author)
                await c.execute("DELETE FROM memory WHERE author=$1", args.author)
                await c.execute("DELETE FROM epistemic_proposition WHERE author=$1", args.author)
                await c.execute("DELETE FROM event WHERE actor=$1", args.author)
                await c.execute("DELETE FROM reflection_segment WHERE author=$1", args.author)
                # A checkpoint can contain participant IDs and pagination positions.
                # Recompute that run from surviving sources.
                await c.execute(
                    """DELETE FROM reflection_segment WHERE run IN (SELECT id FROM event WHERE kind='reflection.run'
                    AND status!='done' AND checkpoint->'scopes' @> jsonb_build_array(jsonb_build_array($1::text)))""",
                    args.author,
                )
                await c.execute(
                    """UPDATE event SET checkpoint='{}',status='pending',due=now() WHERE kind='reflection.run'
                    AND status!='done' AND EXISTS(SELECT FROM jsonb_array_elements(checkpoint->'scopes') s WHERE s->>0=$1)""",
                    args.author,
                )
                await c.execute(
                    """DELETE FROM event WHERE (kind LIKE 'appointment.%' OR kind LIKE 'incident.%'
                    OR kind IN ('memory.corrected','memory.recorded')) AND ref IN (SELECT id FROM inbound WHERE author=$1)
                    OR (kind LIKE 'activity.%' AND ref IN (SELECT id::text FROM activity WHERE commitment IN
                    (SELECT id FROM commitment WHERE author=$1)))""",
                    args.author,
                )
                await c.execute(
                    """UPDATE activity SET commitment=NULL,reason='reserved time'
                    WHERE commitment IN (SELECT id FROM commitment WHERE author=$1)""",
                    args.author,
                )
                await c.execute("DELETE FROM outbox WHERE author=$1", args.author)
                await c.execute("DELETE FROM preference WHERE author=$1", args.author)
                await c.execute("DELETE FROM inbound WHERE author=$1", args.author)
            # Empty invalidation only. Erasure is already committed even if LISTEN is unavailable.
            try:
                await c.execute("NOTIFY celine_forgotten")
            except Exception:
                print("Unable to notify observers. Refresh open observatory tabs.")
            print("Participant records removed.")
            return
        if args.command == "capabilities":
            async with aiohttp.ClientSession() as session:
                gateway = Language.from_env(session, Character(), World())
                gateway.pool = pool
                report = gateway.diagnostics()
                report["visual_renderer"] = await Renderer(gateway.world, session).health()
                try:
                    report["text_model"] = await gateway.discover()
                except Exception as exc:
                    report["text_model"] = type(exc).__name__
                if gateway.world.cfg["optional_models"] and args.live:
                    try:
                        report["vision_probe"] = await Vision(gateway, None).capable()
                    except Exception as exc:
                        report["vision_probe"] = type(exc).__name__
                    vector, _ = embedding_parts(await gateway.embed("cooperation"))
                    report["embedding_dimensions"] = len(vector or [])
                print(json.dumps(report))
            return
        if args.command == "smoke":
            print(
                "database connected; migrations",
                await c.fetchval("SELECT count(*) FROM celine_migration"),
            )
            ok = True
            async with aiohttp.ClientSession() as http:
                async with http.get("http://127.0.0.1:8971/health") as r:
                    print(await r.json())
                    ok = r.status == 200
                try:
                    llm = Language.from_env(http, Character(), World())
                    await llm.discover()
                    print("Inference route configured" if llm.primary.paid else "Local model discovery succeeded")
                except Exception as e:
                    print("LLM model discovery unavailable:", type(e).__name__)
                    ok = False
            raise SystemExit(0 if ok else 1)
        for title, sql in {
            "public_reactions": "SELECT id,kind,occurred_at,left(interpretation,180) AS interpretation,left(reaction,120) AS reaction FROM experience WHERE author IS NULL AND processed_at IS NOT NULL ORDER BY occurred_at DESC LIMIT 6",
            "public_objectives": "SELECT id,kind,description,motivation,progress,status FROM goal WHERE author IS NULL ORDER BY review_at DESC LIMIT 6",
            "needs": "SELECT needs FROM world",
            "subjective_state": "SELECT version,updated_at,state FROM cognitive_state WHERE author=''",
            "cognitive_queue": "SELECT kind,count(*),min(due),max(attempts) FROM cognitive_event WHERE processed_at IS NULL GROUP BY kind",
            "cognitive_history": """SELECT e.id,e.kind,e.origin,e.occurred_at,e.processed_at,t.version,
                t.private_version,t.action,t.memory_ids,t.appraisal,t.changes FROM cognitive_event e
                JOIN cognitive_transition t ON t.event_id=e.id WHERE e.author=''
                ORDER BY e.processed_at DESC,e.id DESC LIMIT 12""",
            "assessment_followups": "SELECT origin,domain,requested_at,goal_id,completed_by FROM assessment_followup ORDER BY requested_at DESC LIMIT 10",
            "intention_history": "SELECT intention_id,at,status,reason FROM intention_transition ORDER BY id DESC LIMIT 15",
            "voice_calls": "SELECT id,origin,state,detail,created_at,expires_at,updated_at,opened FROM voice_call ORDER BY id DESC LIMIT 10",
            "visual_artifacts": "SELECT status,count(*) FROM visual_artifact GROUP BY status",
            "visual_revisions": """SELECT count(*) AS revisions,count(ready_at) AS rendered,
                coalesce(sum(octet_length(specification::text)+coalesce(octet_length(scene::text),0)+
                    coalesce(octet_length(preview),0)),0) AS storage_bytes FROM visual_revision""",
            "visual_jobs": "SELECT state,error,count(*),min(next_at),max(attempts) FROM visual_render_job GROUP BY state,error",
            "visual_intentions": "SELECT status,count(*) FROM intention WHERE kind='SHARE_ARTIFACT' GROUP BY status",
            "stalled_jobs": "SELECT id,kind,status,attempts,due FROM event WHERE status='failed' OR (status='leased' AND due<now()) ORDER BY due LIMIT 15",
            "media_pipeline": "SELECT m.provider,count(DISTINCT m.key) AS discovered,count(DISTINCT e.item) AS considered,count(DISTINCT m.key) FILTER(WHERE m.examined IS NOT NULL) AS examined FROM media_item m LEFT JOIN media_encounter e ON m.key=e.item GROUP BY m.provider",
            "goals": "SELECT id,kind,status,priority,progress,last_progress_at FROM goal ORDER BY review_at LIMIT 12",
            "experiences": "SELECT id,kind,origin,significance,occurred_at,processed_at FROM experience ORDER BY occurred_at DESC LIMIT 12",
            "assessment_progress": "SELECT domain,status,count(*) FROM assessment_episode GROUP BY domain,status ORDER BY domain,status",
            "institution_review": "SELECT assessment,actor,origin,candidates,selected FROM institutional_review ORDER BY origin DESC LIMIT 12",
            "institution_budget": "SELECT day,capacity FROM institutional_budget ORDER BY day DESC LIMIT 12",
            "institution_offers": "SELECT id,domain,origin,available_at,expires_at,consumed_by FROM institutional_offer ORDER BY id DESC LIMIT 12",
            "institution_beliefs": "SELECT observer,proposition,revised_at,observation,prior,estimate FROM world_belief_revision ORDER BY revised_at DESC,observation DESC LIMIT 12",
            "strategy_evidence": """SELECT domain,decision_context,strategy,count(*) AS attempts,round(avg(performance)::numeric,3) AS mean
                FROM strategy_attempt GROUP BY domain,decision_context,strategy ORDER BY domain,decision_context,strategy""",
            "development_history": "SELECT domain,observed_at,origin,previous,estimate,independent_trials FROM development_revision ORDER BY observed_at DESC LIMIT 12",
            "assessment_backlog": """SELECT status,count(*),min(at) AS oldest_experience FROM event
                WHERE kind='experience.interpret' AND status IN ('pending','leased','failed') GROUP BY status""",
            "intentions": "SELECT id,kind,status,priority,origin,last_reason,earliest_at,expires_at FROM intention ORDER BY updated_at DESC LIMIT 20",
            "activity": "SELECT kind,starts,ends,reason FROM activity WHERE status='active'",
            "calendar": "SELECT id,starts,ends,status,cause FROM commitment ORDER BY created DESC LIMIT 12",
            "transitions": "SELECT at,kind,ref,detail FROM event ORDER BY id DESC LIMIT 6",
            "delivery": "SELECT id,reason,state,due,error FROM outbox ORDER BY due DESC LIMIT 8",
            "inbox": "SELECT state,count(*) FROM inbound GROUP BY state",
            "jobs": "SELECT kind,status,count(*) FROM event WHERE dedup IS NOT NULL GROUP BY kind,status",
            "providers": "SELECT * FROM feed_health",
            "usage": "SELECT * FROM daily_usage ORDER BY day DESC LIMIT 30",
            "decisions": "SELECT at,origin,version,selected,preferred,reason,model,task,intention_id,goal_id,components,utility,threshold,eligibility,blocks,retry_at,outcome,validation,runtime_ms FROM decision_trace ORDER BY id DESC LIMIT 12",
            "counters": "SELECT * FROM runtime_counter ORDER BY day DESC LIMIT 20",
            "calendar_outcomes": "SELECT status,count(*) FROM commitment GROUP BY status",
            "media_coverage": "SELECT checkpoint->>'coverage' AS coverage,count(*) FROM event WHERE kind IN ('rss.read','youtube.read') AND status='done' GROUP BY 1",
        }.items():
            print(title, json.dumps([dict(r) for r in await c.fetch(sql)], default=str))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["inspect", "media", "smoke", "capabilities", "forget"])
    p.add_argument("author", nargs="?", default="")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--live", action="store_true", help="run metered vision and embedding probes")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--opportunity", type=int)
    asyncio.run(run(p.parse_args()))
