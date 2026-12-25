"""Recoverable perception and autonomous work on the existing PostgreSQL journal."""

import hashlib
import os
import time
import aiohttp
import re
from datetime import timedelta
from .observatory import runtime
from urllib.parse import urlsplit

from . import abstraction, decision, epistemics, goals, investigation, mental_state, reflection, visual, world_experience
from .autonomy import PLANNED_RECOVERY
from .cognition import (
    ACTIONS,
    RETAIN,
    EVALUATE,
    comprehend,
    comprehension_step,
    decide,
    retention,
    subjective,
    string,
    utility,
)
from .intentions import form_social, queue_discovery
from .db import enqueue, event, log, now, schedule
from .knowledge import embedding_parts
from .knowledge import concepts, retrieve, remember, terms
from .media import (
    PROVIDER_SWITCH, CaptionSources, ProviderNotConfigured, ProviderRateLimited, WebSearch, YouTube,
    admissible, article_url, configured, enabled, parse_feed, videos,
)
from .language import InvalidModelOutput
from .vision import Vision


async def store_item(c, item, at):
    meta = item["metadata"]
    fingerprint = hashlib.sha256(
        (item["title"].casefold() + " " + meta.get("body", "")[:500]).encode()
    ).hexdigest()
    return await c.fetchval(
        """INSERT INTO media_item(key,provider,url,title,topic,metadata,discovered,fingerprint)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT DO NOTHING RETURNING key""",
        item["key"],
        item["provider"],
        item["url"],
        item["title"],
        item["topic"],
        meta,
        at,
        fingerprint,
    )


class Experience:
    def __init__(self, world, language, http, clock=now, authorized=None):
        self.world, self.model, self.public, self.clock = world, language, http, clock
        self.cfg = world.cfg
        self.authorized = authorized
        self.vision = Vision(language, http)
        self.youtube = YouTube(http, CaptionSources(language), self.cfg)
        self.web = WebSearch(http, self.cfg)

    async def stage(self, c, job, at, stage, outcome, **detail):
        runtime.stage(stage)
        await c.execute(
            """INSERT INTO media_stage(opportunity,stage,at,outcome,detail) VALUES($1,$2,$3,$4,$5)
            ON CONFLICT(opportunity,stage) DO UPDATE SET at=$3,outcome=$4,detail=$5""",
            job["id"], stage, at, outcome, detail,
        )

    async def provider_health(self, c):
        runtime.stage("switches")
        at = self.clock()
        for provider in PROVIDER_SWITCH:
            previous = await c.fetchrow("SELECT * FROM media_provider_health WHERE provider=$1", provider)
            status = None
            failures = 0
            capabilities = {}
            if not enabled(self.cfg, provider):
                status = "DISABLED"
            elif not configured(provider) or (
                provider == "rss" and not self.cfg["feeds"]
                or provider == "web" and not self.cfg["web_article_hosts"]
            ):
                status = "NOT_CONFIGURED"
            elif previous and previous["retry_at"] > at and previous["status"] not in ("DISABLED", "NOT_CONFIGURED"):
                continue
            elif provider == "rss":
                health = await c.fetch("SELECT status FROM feed_health WHERE source=ANY($1::text[])",
                                       [feed["id"] for feed in self.cfg["feeds"]])
                good = sum(row["status"] == "ok" for row in health)
                capabilities = {"feeds_reachable": good, "feeds_configured": len(self.cfg["feeds"])}
                status = "AVAILABLE" if good == len(self.cfg["feeds"]) else "DEGRADED" if good or not health else "UNAVAILABLE"
            else:
                try:
                    adapter = self.youtube if provider == "youtube" else self.web
                    with runtime.external("probe"):
                        items = await adapter.discover(c, "cooperation under uncertainty", at)
                    status = "AVAILABLE"
                    capabilities = {"search": "verified", "probe_items": len(items)}
                except (ValueError, KeyError, TypeError, aiohttp.ClientError, TimeoutError) as exc:
                    status = "RATE_LIMITED" if isinstance(exc, ProviderRateLimited) else "UNAVAILABLE"
                    capabilities = {"search": "failed"}
                if provider == "youtube":
                    capabilities.update(
                        metadata="verified" if status == "AVAILABLE" and items else "unverified",
                        transcripts="per video",
                        authorized_captions=bool(os.getenv("CELINE_YOUTUBE_CAPTIONS_TOKEN")),
                        authorized_local_media="per video",
                    )
            if previous and status == previous["status"] and status in ("DISABLED", "NOT_CONFIGURED"):
                continue
            if status in ("DEGRADED", "RATE_LIMITED", "UNAVAILABLE"):
                failures = min(8, 1 + (previous["failures"] if previous else 0))
            delay = min(3600, 30 * 2**failures) if failures else 3600
            await c.execute(
                """INSERT INTO media_provider_health VALUES($1,$2,$3,$4,$5,$6)
                ON CONFLICT(provider) DO UPDATE SET status=$2,checked=$3,retry_at=$4,failures=$5,capabilities=$6""",
                provider, status, at, at + timedelta(seconds=delay), failures, capabilities,
            )
        return False

    async def perceive(self, c, msg, snapshot):
        observations = []
        if msg.get("observations"):
            return msg["observations"]
        caption = msg["body"] + "\n" + str(snapshot["history"][-2:])[:600]
        for a in msg.get("attachments", [])[: self.cfg["images_per_message"]]:
            if a["type"] == "application/x-excalidraw":
                observations.append({"type": "editable_drawing", "id": a["id"], "coverage": "unexamined attachment"})
            else:
                observations.append(await self.vision.inspect(a, caption))
        linked = videos(msg["body"], self.cfg["urls_per_message"])
        for key, stamp in linked.items():
            try:
                item = await self.youtube.shared(c, key, self.clock())
                related = (
                    await retrieve(
                        c,
                        msg["author"],
                        msg["channel"],
                        item["title"] + " " + msg["body"],
                        self.clock(),
                    )
                    if self.cfg["retention"]
                    else []
                )
                note = (
                    await comprehend(self.model, item, related, task="shared_reading")
                    if self.cfg["optional_models"]
                    else {"claim": item["title"]}
                )
                observations.append(
                    dict(
                        type="youtube",
                        id=key,
                        timestamp=stamp,
                        title=item["title"],
                        coverage=item["metadata"]["coverage"],
                        note=note,
                    )
                )
            except Exception as e:
                log(
                    "perception.unavailable", provider="youtube", error=type(e).__name__
                )
                observations.append(
                    dict(type="youtube", id=key, coverage="unavailable")
                )
        remaining = self.cfg["urls_per_message"] - len(linked)
        for url in dict.fromkeys(re.findall(r"https://[^\s<>()]+", msg["body"])):
            if remaining <= 0:
                break
            url = url.rstrip(".,!?")
            feed = next(
                (
                    f
                    for f in self.cfg["feeds"]
                    if admissible(
                        url, {urlsplit(f["url"]).hostname, *f.get("article_hosts", [])}
                    )
                ),
                None,
            )
            if not feed:
                continue
            remaining -= 1
            observation = {
                "type": "article",
                "id": hashlib.sha256(url.encode()).hexdigest(),
                "coverage": "unavailable",
            }
            try:
                item = await article_url(self.public, url, feed, self.cfg)
                related = (
                    await retrieve(
                        c, msg["author"], msg["channel"], item["title"], self.clock()
                    )
                    if self.cfg["retention"]
                    else []
                )
                note = (
                    await comprehend(self.model, item, related, "shared_reading")
                    if self.cfg["optional_models"]
                    else {"claim": item["title"]}
                )
                observation.update(
                    title=item["title"],
                    coverage=item["metadata"]["coverage"],
                    note=note,
                )
            except Exception as e:
                log(
                    "perception.unavailable", provider="article", error=type(e).__name__
                )
            observations.append(observation)
        if observations:
            await c.execute(
                "UPDATE inbound SET observations=$2 WHERE id=$1",
                msg["id"],
                observations,
            )
        return observations

    async def poll(self, c, job, at):
        feed = next(
            (f for f in self.cfg["feeds"] if f["id"] == job["detail"]["feed"]), None
        )
        if not feed or not self.cfg["rss_reading"]:
            return
        try:
            raw = await self.public.get(
                feed["url"],
                {urlsplit(feed["url"]).hostname},
                2_000_000,
                {
                    "application/rss+xml",
                    "application/atom+xml",
                    "application/xml",
                    "text/xml",
                    "application/rdf+xml",
                },
            )
            items = parse_feed(raw, feed, self.cfg["media_characters"])
            async with c.transaction():
                await self.stage(c, job, at, "acquisition",
                                 "acquired" if items else "provider_returned_no_candidates",
                                 feed=feed["id"], count=len(items))
                for item in items:
                    if await store_item(c, item, at):
                        await event(
                            c,
                            at,
                            "rss.article.discovered",
                            item["key"],
                            actor="rss",
                            parent_id=job["id"],
                        )
                await c.execute(
                    """INSERT INTO feed_health VALUES($1,$2,$3,0,$2,'ok')
                    ON CONFLICT(source) DO UPDATE SET success=$2,last_item=$3,errors=0,checked=$2,status='ok'""",
                    feed["id"],
                    at,
                    items[0]["key"] if items else None,
                )
        except Exception as e:
            await self.stage(c, job, at, "acquisition",
                             "provider_rate_limited" if isinstance(e, ProviderRateLimited) else "provider_unavailable",
                             feed=feed["id"], error=type(e).__name__)
            await c.execute(
                """INSERT INTO feed_health(source,errors,checked,status) VALUES($1,1,$2,$3)
                ON CONFLICT(source) DO UPDATE SET errors=feed_health.errors+1,checked=$2,status=$3""",
                feed["id"],
                at,
                type(e).__name__,
            )
            raise

    async def choice(self, c, job, at):
        provider = job["kind"].split(".")[0]
        profile = await c.fetch("SELECT * FROM interest ORDER BY topic")
        rng = self.world.rng(job["ref"])
        question = await c.fetchrow(
            """SELECT * FROM research_question WHERE status='open'
            AND updated >= $1::timestamptz - interval '14 days'
            ORDER BY salience * exp(-extract(epoch FROM ($1::timestamptz-updated))/604800) DESC,
            updated, id LIMIT 1""",
            at,
        )
        draw = rng.random()
        topic = rng.choices(
            [r["topic"] for r in profile], weights=[0.12 + r["weight"] * 2 ** (-max(0, (at - r["last_used"]).days) / 45) if r["last_used"] else 0.12 + r["weight"] for r in profile]
        )[0]
        query = topic
        if job["detail"].get("goal"):
            question = await c.fetchrow(
                """SELECT q.* FROM research_question q JOIN goal g ON g.question_id=q.id
                WHERE g.id=$1 AND g.status='ACTIVE' AND q.status='open'""",
                job["detail"]["goal"],
            )
            if not question:
                return {}
        if question and (job["detail"].get("goal") or draw < 0.75):
            topic, query = question["topic"], question["question"]
        elif draw > 0.95:
            query = rng.choice(
                ["science of language", "history of mathematics", "music perception"]
            )
        elif draw > 0.75:
            query = topic + " comparative examples"
        saved = await c.fetchval(
            "SELECT key FROM media_item WHERE provider=$1 AND saved_for<=$2 ORDER BY saved_for LIMIT 1",
            provider,
            at,
        )
        rejected = {}
        acquired = None
        if saved:
            keys = [saved]
        elif provider in ("youtube", "web"):
            try:
                items = await (self.youtube if provider == "youtube" else self.web).discover(c, query, at)
            except ProviderNotConfigured:
                await self.stage(c, job, at, "acquisition", "provider_not_configured", query=query)
                return {}
            except (ValueError, KeyError, TypeError, aiohttp.ClientError, TimeoutError) as exc:
                await self.stage(c, job, at, "acquisition",
                                 "provider_rate_limited" if isinstance(exc, ProviderRateLimited) else "provider_unavailable",
                                 query=query, error=type(exc).__name__)
                raise
            acquired = len(items)
            for item in items:
                if provider == "youtube" and not (
                    self.cfg["video_min_seconds"]
                    <= item["metadata"]["seconds"]
                    <= self.cfg["video_max_seconds"]
                ):
                    rejected[item["key"]] = "duration_out_of_range"
                    continue
                item["topic"] = topic
                await store_item(c, item, at)
            keys = [item["key"] for item in items if item["key"] not in rejected]
        else:
            keys = None
        if acquired is None:
            acquired = len(keys) if keys is not None else await c.fetchval(
                "SELECT count(*) FROM media_item WHERE provider=$1", provider
            )
        await self.stage(c, job, at, "acquisition",
                         "acquired" if acquired else "provider_returned_no_candidates",
                         query=query, count=acquired, rejected=rejected,
                         feeds=[feed["id"] for feed in self.cfg["feeds"]] if provider == "rss" else [])
        investigating = question is not None and query == question["question"]
        rows = await c.fetch(
            """SELECT m.key,m.title,m.topic,m.metadata->>'coverage' AS coverage,
            left(m.metadata->>'body',240) AS description FROM media_item m
            LEFT JOIN interest i ON i.topic=m.topic WHERE m.provider=$1 AND (m.examined IS NULL OR m.key=$7)
            AND NOT EXISTS(SELECT FROM media_encounter e WHERE e.item=m.key AND e.session!=$5 AND e.at>$6)
            AND ($2::text[] IS NULL OR m.key=ANY($2))
            AND NOT EXISTS(SELECT FROM investigation_attempt a WHERE a.question_id=$8 AND a.source_item=m.key)
            ORDER BY (m.topic=$3) DESC,
            (CASE WHEN $8::bigint IS NOT NULL THEN m.metadata->>'coverage' IN ('feed content','accessible article text') END) DESC NULLS LAST,
            i.weight DESC NULLS LAST,
            m.discovered DESC,m.key LIMIT $4""",
            provider,
            keys,
            topic,
            self.cfg[provider + "_candidates"],
            job["id"],
            at - timedelta(hours=self.cfg["topic_cooldown_hours"]),
            saved,
            question["id"] if investigating else None,
        )
        if not rows:
            if acquired:
                await self.stage(c, job, at, "selection", "all_candidates_ineligible")
            return {}
        options = {r["key"] for r in rows}
        evidence = []
        if investigating:
            evidence = [
                dict(row) for row in await c.fetch(
                    """SELECT r.role,left(r.passage,350) AS passage,e.ref AS source
                    FROM research_evidence r JOIN event e ON e.id=r.origin
                    WHERE r.question_id=$1 AND e.at<=$2 ORDER BY e.at DESC,e.id DESC LIMIT 6""",
                    question["id"], at,
                )
            ]

        def valid(raw):
            key = raw.get("key")
            if (
                set(raw) != {"key"}
                or key is not None
                and (not isinstance(key, str) or key not in options)
            ):
                raise ValueError("invalid candidate")
            return key

        key = await decide(
            self.model,
            "discovery",
            ("Select a source likely to supply evidence that distinguishes possible answers to the question. "
             "Compare its relevance and likely coverage with the supplied evidence, avoid repeating an investigated "
             "source, and return null if no candidate can reduce uncertainty. Return only key (supplied ID or null)."
             if investigating else "Select one candidate worth examining given your interests and recent experience. "
             "Return only key (supplied ID or null for no action)."),
            {
                "candidates": [dict(r) for r in rows],
                "related": await retrieve(c, None, None, query, at, 4)
                if self.cfg["retention"]
                else [],
                "question": query,
                **({"structural_analogies": await abstraction.recall(c, None, None, query, at)} if investigating else {}),
                **({"evidence_to_date": evidence, "next_action": question["next_action"]} if investigating else {}),
                "interests": [(r["topic"], r["weight"]) for r in profile],
            },
            valid,
        )
        await self.stage(c, job, at, "selection",
                         "selected" if key else "character_declined_examination",
                         item=key, selected=next((dict(r) for r in rows if r["key"] == key), None),
                         rejected={r["key"]: "preferred_other_candidate" if key else "declined"
                                             for r in rows if r["key"] != key})
        await c.executemany(
            "INSERT INTO media_encounter VALUES($1,$2,$3,$4) ON CONFLICT DO NOTHING",
            [(job["id"], r["key"], at, r["key"] == key) for r in rows],
        )
        if saved and key != saved:
            await c.execute(
                "UPDATE media_item SET saved_for=$2 WHERE key=$1",
                saved,
                at + timedelta(hours=self.cfg["topic_cooldown_hours"]),
            )
        return (
            {
                "item": key,
                "question": question["id"]
                if question and query == question["question"]
                else None,
            }
            if key
            else {}
        )

    async def read(self, c, job, at):
        provider = job["kind"].split(".")[0]
        if (
            not self.cfg["optional_models"]
            or not enabled(self.cfg, provider)
        ):
            await self.stage(c, job, at, "opportunity", "provider_disabled")
            return True
        state = dict(job["checkpoint"])
        await self.stage(c, job, job["at"], "opportunity", "opportunity_created", provider=provider)
        local_day = at.astimezone(self.world.zone).date()
        expired_opportunity = (
            not state
            and not job["detail"].get("intention")
            and job["at"].astimezone(self.world.zone).date() != local_day
        )
        if expired_opportunity or at - job["at"] > timedelta(
            days=self.cfg["working_days"]
        ):
            await self.stage(c, job, at, "examination", "opportunity_expired")
            await self.trace(c, job, at, "DO_NOTHING", "expired_opportunity")
            return True
        activity = await c.fetchrow("SELECT * FROM activity WHERE status='active'")
        if (
            not activity
            or activity["ends"] <= at
            or activity["kind"] not in ("rest", "read")
        ):
            if not job["detail"].get("intention") and at - job["at"] > timedelta(
                days=1
            ):
                return True
            await self.delay(c, job, at + timedelta(minutes=10))
            return False
        if activity["reason"] == PLANNED_RECOVERY:
            await self.delay(c, job, activity["ends"])
            return False
        if not state:
            state = await self.choice(c, job, at)
            if not state:
                return True
            await reflection.checkpoint(c, job, state)
            return False
        item = await c.fetchrow(
            "SELECT * FROM media_item WHERE key=$1 AND (examined IS NULL OR saved_for<=$2)",
            state["item"],
            at,
        )
        if not item:
            return True
        item = dict(item)
        retained = self.cfg["retention"]
        related = []
        if retained:
            query = item["title"] + " " + item["topic"]
            related = await retrieve(c, None, None, query, at, limit=8)
            if note := state.get("note"):
                review_query = query + " " + note["claim"]
                reconsider = await retrieve(c, None, None, review_query, at, limit=4, review=True)
                related = list({m["id"]: m for m in [*reconsider, *related]}.values())
        if "note" not in state:
            feed = next((feed for feed in self.cfg["feeds"]
                         if feed["id"] == item["metadata"].get("feed")), None)
            if provider == "web" and admissible(item["url"], set(self.cfg["web_article_hosts"])):
                feed = {"url": item["url"], "article_hosts": self.cfg["web_article_hosts"], "topic": item["topic"]}
            if provider == "youtube" or feed:
                material = state.get("material", state.get("transcript"))
                if material is None:
                    if provider == "youtube":
                        item = await self.youtube.captions(item, c, at)
                    elif item["metadata"]["coverage"] != "feed content":
                        try:
                            article = await article_url(self.public, item["url"], feed, self.cfg)
                            if article["metadata"]["body"]:
                                item["metadata"].update(article["metadata"])
                        except (ValueError, aiohttp.ClientError, TimeoutError):
                            pass
                    state["material"] = item["metadata"]
                else:
                    item["metadata"] = material
            if "reading_depth" not in state:
                state["reading_depth"] = (
                    "critical" if state.get("question") or any(m["belief_status"] == "contested" for m in related)
                    else "structured" if len(item["metadata"].get("body", "")) > self.cfg["chunk_characters"]
                    else "ordinary"
                )
            try:
                note = await comprehension_step(
                    self.model, item, related, state.setdefault("progress", {}),
                    depth=state["reading_depth"],
                )
            except (InvalidModelOutput, TimeoutError, aiohttp.ClientError) as exc:
                await self.stage(c, job, at, "examination", "comprehension_failed",
                                 item=item["key"], coverage=item["metadata"]["coverage"],
                                 error=type(exc).__name__)
                raise
            if note is not None:
                state.update(
                    note=note, coverage=item["metadata"]["coverage"],
                    passage=item["metadata"].get("body", "")[:2 * self.cfg["chunk_characters"]],
                    excerpts=state["progress"].get("evidence_passages", []),
                )
                await self.stage(c, job, at, "examination", "comprehended",
                                 item=item["key"], coverage=state["coverage"], depth=state["reading_depth"])
                state.pop("progress", None)
                state.pop("transcript", None)
                state.pop("material", None)
            await reflection.checkpoint(c, job, state)
            return False
        item["metadata"]["coverage"] = state["coverage"]
        note = state["note"]
        # Independent retention sees only public experiences. Private conversations affect sharing only.
        if "retention" not in state:
            source_excerpts = [state.get("passage", ""), *state.get("excerpts", [])]

            def validate_reading(raw):
                assessment = raw.get("assessment")
                decision = retention(
                    {k: v for k, v in raw.items() if k not in ("assessment", "abstraction")},
                    {m["id"] for m in related},
                )
                if assessment is not None:
                    if not isinstance(assessment, dict) or set(assessment) != {"quote", "quality", "reason"}:
                        raise InvalidModelOutput("reading assessment")
                    quote = string(assessment, "quote", 500)
                    quality = assessment["quality"]
                    if not any(quote in excerpt for excerpt in source_excerpts) or quality not in ("limited", "substantial"):
                        raise InvalidModelOutput("reading quotation or quality")
                    if state["coverage"] in ("feed excerpt", "search excerpt", "abstract"):
                        quality = "limited"
                    decision["assessment"] = {
                        "quote": quote, "quality": quality,
                        "reason": string(assessment, "reason", 300),
                    }
                if raw.get("abstraction") is not None:
                    if assessment is None or state.get("reading_depth") not in ("structured", "critical"):
                        raise InvalidModelOutput("abstraction requires an assessed source passage")
                    decision["abstraction"] = abstraction.candidate(raw["abstraction"])
                return decision

            try:
                state["retention"] = (
                    await decide(
                        self.model,
                        "reading",
                        RETAIN + """
For a consequential CREATE, MERGE or CONTRADICT, add assessment only when the supplied source excerpt addresses the same
population, time and conditions. Its fields are quote (an exact excerpt, at most 500 characters),
quality (limited for indirect evidence, substantial for explicit findings with traceable methods),
and reason (which observations and limitations justify the relationship, at most 300 characters).
An alternative interpretation on its own is not empirical evidence. Otherwise omit assessment.
""" + (abstraction.EXTRACT if state.get("reading_depth") in ("structured", "critical") else ""),
                        {
                            "source_excerpts": source_excerpts,
                            **({"mechanisms": abstraction.MECHANISMS}
                               if state.get("reading_depth") in ("structured", "critical") else {}),
                            "observation": note,
                            "source": item["title"],
                            "coverage": state["coverage"],
                            "memories": related,
                        },
                        validate_reading,
                    )
                    if retained
                    else {"action": "NO_ACTION"}
                )
            except (InvalidModelOutput, TimeoutError, aiohttp.ClientError) as exc:
                state["retention"] = {"action": "NO_ACTION"}
                state["retention_failure"] = type(exc).__name__
            if (
                state["coverage"] in ("metadata only", "unavailable")
                and state["retention"]["action"] != "NO_ACTION"
            ):
                state["retention"].update(
                    action="CREATE",
                    ref=None,
                    topic=item["title"][:80],
                    fact="Available title only: " + item["title"][:400],
                    confidence=0.7,
                )
                state["retention"].pop("assessment", None)
                state["retention"].pop("abstraction", None)
            if state["retention"]["action"] not in ("NO_ACTION", "ARCHIVE"):
                state["embedding"] = await self.model.embed(state["retention"]["fact"])
            await reflection.checkpoint(c, job, state)
            return False
        target = await c.fetchrow("""SELECT i.* FROM inbound i LEFT JOIN preference p ON i.author=p.author
            WHERE guild IS NULL AND coalesce(p.outreach,true) ORDER BY at DESC LIMIT 1""")
        if target and self.authorized and not self.authorized(target):
            target = None
        recent = await c.fetch(
            "SELECT title,topic FROM media_item WHERE examined IS NOT NULL ORDER BY examined DESC LIMIT 8"
        )
        started = time.monotonic()
        social = state.get("appraisal")
        if social is None:
            # Give the existing appraisal a relevance signal without putting
            # participant text into private research memories.
            matches = await retrieve(
                c, target["author"], target["channel"], item["title"] + " " + item["topic"],
                at, categories=["participant"],
            ) if target and retained else []
            social = await decide(
                self.model,
                "discovery",
                EVALUATE,
                {
                    "source": {
                        "title": item["title"],
                        "coverage": state["coverage"],
                        "note": note,
                    },
                    "active_goals": [
                        dict(r)
                        for r in await c.fetch(
                            "SELECT kind,description FROM goal WHERE author IS NULL AND status='ACTIVE' ORDER BY priority DESC LIMIT 3"
                        )
                    ],
                    "recent_experiences": [
                        dict(r)
                        for r in await c.fetch(
                            "SELECT kind,interpretation FROM experience WHERE author IS NULL AND processed_at IS NOT NULL ORDER BY occurred_at DESC LIMIT 3"
                        )
                    ],
                    "related": related[:4],
                    "previously_examined": [dict(r) for r in recent],
                    "participant_interest_match": max((m["match"] for m in matches), default=0),
                    **await mental_state.snapshot(c, at, mental_state.PRIVATE),
                    "interests": [
                        dict(r)
                        for r in await c.fetch(
                            "SELECT topic,weight FROM interest ORDER BY weight DESC LIMIT 12"
                        )
                    ],
                    "needs": await c.fetchval("SELECT needs FROM world"),
                    "questions": [
                        dict(r)
                        for r in await c.fetch(
                            "SELECT topic,question FROM research_question WHERE status='open' LIMIT 5"
                        )
                    ],
                },
                subjective,
            )
            state["appraisal"] = social
            state["appraisal_ms"] = int((time.monotonic() - started) * 1000)
            await reflection.checkpoint(c, job, state)
            return False
        runtime_ms = state.get("appraisal_ms")
        query = item["title"] + " " + item["topic"]
        scoped = (
            await retrieve(
                c,
                target["author"],
                target["channel"],
                query,
                at,
                vector=await self.model.embed(query),
            )
            if target and retained
            else []
        )
        relevance = max((m["match"] for m in scoped if m["source"]), default=0)
        repetition = max(
            (m["match"] for m in related if m["category"] in ("rss", "youtube", "web")),
            default=0,
        )
        repeated = False
        if target:
            # A recent sourced discussion can affect novelty even without retained memories.
            dialogue = await c.fetch(
                """SELECT body FROM inbound WHERE author=$1 AND channel=$2
                AND at BETWEEN $3 AND $4 ORDER BY at DESC LIMIT 8""",
                target["author"],
                target["channel"],
                at - timedelta(hours=self.cfg["topic_cooldown_hours"]),
                at,
            )
            words = terms(query)
            overlap = max(
                (len(words & terms(r["body"])) / max(1, len(words)) for r in dialogue),
                default=0,
            )
            relevance = max(relevance, overlap)
            adjusted_novelty = social["novelty"] * (1 - overlap)
            repeated = await c.fetchval(
                """SELECT EXISTS(SELECT FROM outbox o JOIN intention i ON i.id=o.intention_id
                WHERE i.author=$1 AND i.channel=$2 AND i.payload->>'item'=$3 AND o.state='sent')""",
                target["author"],
                target["channel"],
                item["key"],
            )
            repetition = max(repetition, float(repeated))
        components, score = utility(
            {**social, "novelty": adjusted_novelty if target else social["novelty"]},
            relevance,
            repetition,
            self.cfg["sharing_weights"],
        )
        action = social["preferred_action"]
        purpose = social.get("communicative_purpose")
        if not purpose and action == "SHARE":
            purpose = "SEEK_OPINION" if social["unresolved_question"] else "SHARE_PERSONAL_INTEREST"
        motivated = purpose and action != "DISCARD" and state["coverage"] != "unavailable"
        share_now = motivated and target and self.cfg["proactive"] and not repeated and (
            action == "SHARE" or social["desire_to_discuss"] >= 0.55
            or (action == "CONTINUE_READING" and social["desire_to_discuss"] >= 0.5
                and score >= self.cfg["proactive_threshold"])
        )
        reason = "communicative_motivation" if share_now else "private_appraisal"
        if action == "SHARE" and not share_now:
            action = "DO_NOTHING"
        answer = None
        if state.get("question") and state["coverage"] not in (
            "unavailable",
            "metadata only",
        ):
            question = await c.fetchval(
                "SELECT question FROM research_question WHERE id=$1 AND status='open'",
                state["question"],
            )
            passages = [
                state.get("passage", item["metadata"].get("body", "")[:3000]),
                *state.get("excerpts", []),
            ]
            if question and any(passages):

                def supported(raw):
                    quote = string(raw, "answer_quote", 500, True)
                    if quote and not any(quote in passage for passage in passages):
                        raise InvalidModelOutput("answer evidence")
                    return quote

                answer = await decide(
                    self.model,
                    "reading",
                    "Return answer_quote, an exact passage that directly answers the question, or an empty string.",
                    {"question": question, "passage": "\n\n".join(passages)},
                    supported,
                )
        async with c.transaction():
            current = await c.fetchrow(
                "SELECT current_activity,version FROM world FOR UPDATE"
            )
            if (
                current["current_activity"] != activity["id"]
                or activity["ends"] <= self.clock()
            ):
                await self.delay(c, job, self.clock() + timedelta(minutes=5))
                return False
            journal = await c.fetchval(
                "SELECT status FROM event WHERE id=$1 FOR UPDATE", job["id"]
            )
            examined = await c.fetchval(
                "SELECT examined FROM media_item WHERE key=$1 FOR UPDATE", item["key"]
            )
            if journal == "done" or examined != item["examined"]:
                return True
            origin = await event(
                c,
                at,
                provider + ".examined",
                item["key"],
                actor="self",
                parent_id=job["id"],
                coverage=state["coverage"],
                topic=item["topic"],
            )
            if provider == "web":
                await mental_state.queue(
                    c, f"event:{origin}", "web.examined", origin, at, at,
                    mental_state.PRIVATE, {"topic": item["topic"], "coverage": state["coverage"]},
                )
            row = (
                await reflection.apply(
                    c, job, state["retention"], (None, None), at, provider,
                    provenance_origin=origin, record_key="media:" + item["key"],
                    source_item=item["key"],
                    evidence=epistemics.reading_evidence(
                        item["key"], state["retention"].get("assessment"),
                    ),
                )
                if retained
                else None
            )
            if row:
                mechanism = state["retention"].get("abstraction")
                if mechanism:
                    await abstraction.save(c, row, origin, mechanism, at)
                await c.execute(
                    "UPDATE memory SET concepts=$2,embedding=$3,embedding_space=$4 WHERE id=$1",
                    row,
                    concepts(
                        item["title"]
                        + " "
                        + note["claim"]
                        + " "
                        + note["interpretation"]
                    ),
                    *embedding_parts(state.get("embedding")),
                )
            if not state.get("question") and action != "DISCARD" and (
                social["unresolved_question"]
                or note["question"] and (
                    action == "CONTINUE_READING"
                    or social["engagement"] >= 0.7
                    or state["retention"]["action"] == "CONTRADICT"
                )
            ):
                note = {
                    **note,
                    "question": social["unresolved_question"] or note["question"],
                }
                await goals.open_question(c, self.world, origin, item["topic"], note["question"],
                                          social["interpretation"], at, social["engagement"], row)
            research_outcome = None
            if state.get("question"):
                research_outcome = await investigation.record(
                    c, state["question"], origin, item["key"], at, answer,
                    state["retention"].get("assessment"),
                    state["retention"]["action"] == "CONTRADICT",
                    social["interpretation"], self.cfg["research_depth"],
                )
            signal = (
                0.7 if research_outcome in ("candidate_answer", "conflicting_evidence") else 0.3
            ) if state.get("question") else social["engagement"]
            previous_weight = await c.fetchval("SELECT weight FROM interest WHERE topic=$1", item["topic"])
            if previous_weight is None and state["coverage"] not in ("metadata only", "unavailable") and (
                social["unresolved_question"] or note["question"]
            ) and signal >= 0.5:
                await c.execute(
                    """INSERT INTO interest(topic,weight,initial,last_used,origin)
                    SELECT $1,.3,.3,$2,$3
                    WHERE (SELECT count(*) FROM interest WHERE interest.origin IS NOT NULL)<30
                    ON CONFLICT DO NOTHING""",
                    item["topic"], at, origin,
                )
            new_weight = await c.fetchval(
                """UPDATE interest SET weight=weight*(1-$2)+$2*$3,last_used=$4 WHERE topic=$1 RETURNING weight""",
                item["topic"], self.cfg["interest_alpha"], signal, at,
            )
            if new_weight is not None:
                await event(
                    c, at, "interest.updated", item["topic"], actor="self", parent_id=origin,
                    engagement=signal, previous_weight=previous_weight, new_weight=new_weight,
                    change=new_weight - (previous_weight or 0),
                )
            if row and signal > 0.75 and note["question"]:
                await c.execute(
                    """INSERT INTO interest(topic,parent,weight,initial,last_used,origin)
                    SELECT $1,topic,.45,.45,$3,$4 FROM interest WHERE topic=$2 AND parent IS NULL
                    AND (SELECT count(*) FROM interest WHERE parent IS NOT NULL OR interest.origin IS NOT NULL)<30
                    ON CONFLICT DO NOTHING""",
                    state["retention"]["topic"],
                    item["topic"],
                    at,
                    origin,
                )
            experience_id = await c.fetchval(
                """INSERT INTO experience(identity,origin,kind,occurred_at,facts,outcome,significance,
                interpretation,reaction,evidence_refs,processed_at) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,ARRAY[$2::bigint],$4)
                ON CONFLICT(identity) DO UPDATE SET identity=excluded.identity RETURNING id""",
                f"media:{job['id']}",
                origin,
                provider,
                at,
                {
                    "title": item["title"],
                    "url": item["url"],
                    "coverage": state["coverage"],
                    "item": item["key"],
                    "topic": item["topic"],
                },
                {"observation": note, "answer_quote": answer},
                social["significance"],
                social["interpretation"],
                social["reaction"],
            )
            if action != "DISCARD":
                await visual.consider(c, self.world, experience_id, origin, at)
            await self.stage(c, job, at, "appraisal",
                             "discarded" if action == "DISCARD" else "examined_privately" if not share_now else "appraised",
                             preference=social["preferred_action"], evaluation=social,
                             components=components, utility=score)
            intention = None
            if motivated:
                await c.execute(
                    """INSERT INTO discovery_motivation VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$9)
                    ON CONFLICT(experience_id) DO NOTHING""",
                    experience_id, item["topic"], purpose, social["reaction"],
                    social["desire_to_discuss"], social["engagement"], [row] if row else [],
                    [origin], at,
                )
            if research_outcome in ("candidate_answer", "conflicting_evidence"):
                await c.execute(
                    """UPDATE discovery_motivation SET salience=least(1,salience + .15),
                    last_reinforced_at=$2,evidence_refs=array_append(evidence_refs,$3)
                    WHERE experience_id IN (
                        SELECT experience_id FROM discovery_motivation WHERE subject=$1
                        AND experience_id<>$4 AND last_reinforced_at > $2::timestamptz - interval '7 days'
                        ORDER BY last_reinforced_at DESC LIMIT 3)
                    AND NOT $3=ANY(evidence_refs)""",
                    item["topic"], at, origin, experience_id,
                )
            if share_now:
                action = "SHARE"
                intention = await queue_discovery(c, self.world, experience_id, target, at, score)
                await self.stage(c, job, at, "intention",
                                 "intention_formed" if intention else "duplicate_source",
                                 intention=intention)
            await self.trace(
                c, {**job, "id": origin}, at, action, reason, [row] if row else []
            )
            await c.execute(
                "UPDATE decision_trace SET preferred=$2,components=$3,utility=$4,threshold=$5,task='discovery',runtime_ms=$6,author=$7,channel=$8,intention_id=$9 WHERE origin=$1",
                origin,
                social["preferred_action"],
                components,
                score,
                None,
                runtime_ms,
                target["author"] if target else None,
                target["channel"] if target else None,
                intention,
            )
            await c.execute(
                "UPDATE media_item SET examined=$2,saved_for=$3 WHERE key=$1",
                item["key"],
                at,
                at + timedelta(hours=self.cfg["topic_cooldown_hours"])
                if action == "SAVE_FOR_LATER" and item["examined"] is None
                else None,
            )
            if job["detail"].get("intention"):
                await c.execute(
                    "UPDATE intention SET status='FULFILLED',last_reason='examined',updated_at=$2 WHERE id=$1",
                    job["detail"]["intention"],
                    at,
                )
            await c.execute(
                "UPDATE event SET status='done',checkpoint=$2 WHERE id=$1",
                job["id"],
                {
                    "item": item["key"],
                    "note": note,
                    "evaluation": social,
                    "retention_failure": state.get("retention_failure"),
                    "coverage": state["coverage"],
                },
            )
        return True

    async def trace(self, c, job, at, action, reason, refs=None):
        await c.execute(
            """INSERT INTO decision_trace(at,origin,version,selected,reason,model,refs,candidates,activity,outcome,validation)
            SELECT $1,$2,version,$3,$4,$5,$6,$7,current_activity,$8,$9 FROM world""",
            at,
            job["id"],
            action,
            reason,
            getattr(self.model, "used_models", {}).get(
                "discovery", getattr(self.model, "model", None)
            ),
            refs or [],
            list(ACTIONS),
            "queued" if action == "SHARE" else "private",
            "rejected" if reason == "invalid_model_output" else "accepted",
        )

    async def delay(self, c, job, at):
        await c.execute(
            "UPDATE event SET status='pending',due=$2 WHERE id=$1", job["id"], at
        )

    async def summarize_thread(self, c, job):
        target = await c.fetchrow(
            "SELECT * FROM inbound WHERE id=$1", job["detail"]["message"]
        )
        if not target or not self.cfg["retention"] or not self.cfg["optional_models"]:
            return True
        thread = await c.fetchrow(
            "SELECT * FROM conversation_thread WHERE author=$1 AND channel=$2",
            target["author"],
            target["channel"],
        )
        if not thread or thread["summary_at"] and thread["summary_at"] >= target["at"]:
            return True
        state = job["checkpoint"]
        baseline = thread["summary_at"].isoformat() if thread["summary_at"] else None
        if state.get("baseline") != baseline:
            state = {}
        rows = await c.fetch(
            """SELECT * FROM (SELECT at,id,body,'participant' AS role FROM inbound WHERE author=$1 AND channel=$2
            UNION ALL SELECT sent_at,id,body,'celine' FROM outbox WHERE author=$1 AND channel=$2
            AND state='sent' AND reason!='webhook') t WHERE at<= $3 AND ($4::timestamptz IS NULL OR at>$4)
            ORDER BY at,id LIMIT 1 OFFSET $5""",
            target["author"],
            target["channel"],
            target["at"],
            thread["summary_at"],
            state.get("offset", 0),
        )
        if not rows:
            await c.execute(
                "UPDATE conversation_thread SET summary=$3,summary_at=$4 WHERE author=$1 AND channel=$2",
                target["author"],
                target["channel"],
                state.get("summary", thread["summary"]),
                target["at"],
            )
            return True
        # Bound one call even when a participant sends a maximum-length message.
        first = rows[0]
        begin = state.get("chars", 0)
        end = begin + 3500
        note = await decide(
            self.model,
            "reflection",
            reflection.EPISODE,
            {
                "previous": state.get("summary", thread["summary"]),
                "role": first["role"],
                "record": first["body"][begin:end],
            },
            lambda raw: string(raw, "summary", 900, True),
        )
        consumed = end >= len(first["body"])
        await reflection.checkpoint(
            c,
            job,
            {
                "summary": note,
                "baseline": baseline,
                "offset": state.get("offset", 0) + int(consumed),
                "chars": 0 if consumed else end,
            },
        )
        return False

    async def interpret_experience(self, c, job, at):
        exp = await c.fetchrow(
            "SELECT * FROM experience WHERE id=$1 AND processed_at IS NULL AND author IS NULL",
            job["detail"]["experience"],
        )
        if not exp:
            return
        state = await mental_state.snapshot(c, at, mental_state.PRIVATE)
        retrospective = job["detail"].get("retrospective", False) or (
            self.cfg.get("causal_assessments")
            and exp["kind"] == "session"
            and at - exp["occurred_at"] >= timedelta(minutes=15)
        )
        if retrospective:
            context = {
                "processing_mode": "retrospective. Interpret this recorded episode without inferring present conditions.",
                "occurred_at": exp["occurred_at"],
                "related_beliefs": [],
                "needs": {key: exp["facts"][key] for key in ("attention", "energy") if key in exp["facts"]},
            }
        else:
            context = {
                **state,
                "related_beliefs": await retrieve(c, None, None, exp["kind"], at, 4),
                "needs": await c.fetchval("SELECT needs FROM world"),
            }
        judgment = await decide(
            self.model,
            "experience",
            EVALUATE,
            {
                "canonical_observation": {
                    k: exp[k] for k in ("kind", "facts", "outcome")
                },
                **context,
            },
            subjective,
        )
        chosen = None
        choice = None
        candidates = {}
        target = None
        if not retrospective and judgment["preferred_action"] == "SHARE" and self.cfg["proactive"]:
            target = await c.fetchrow("""SELECT i.*,t.unresolved FROM inbound i LEFT JOIN preference p ON p.author=i.author
                LEFT JOIN conversation_thread t ON (i.author,i.channel)=(t.author,t.channel)
                WHERE guild IS NULL AND coalesce(p.outreach,true) ORDER BY i.at DESC LIMIT 1""")
            if target and (not self.authorized or self.authorized(target)):
                candidates = {
                    "share": {
                        "kind": "SHARE_EXPERIENCE",
                        "evidence_refs": [exp["origin"]],
                        "motivation": judgment["interpretation"],
                    }
                }
                if judgment["unresolved_question"]:
                    candidates["initiate"] = {
                        "kind": "INITIATE_CONVERSATION",
                        "question": judgment["unresolved_question"],
                        "evidence_refs": [exp["origin"]],
                    }
                if target["unresolved"]:
                    candidates["resume"] = {
                        "kind": "RESUME_TOPIC",
                        "topic": target["unresolved"],
                        "evidence_refs": [exp["origin"]],
                    }
                choice = await decision.select(
                    self.model,
                    candidates,
                    {
                        "experience": dict(exp),
                        "needs": await c.fetchval("SELECT needs FROM world"),
                    },
                )
                if choice["selected_candidate"]:
                    chosen = {
                        **candidates[choice["selected_candidate"]],
                        "motivation": choice["motivation"],
                    }
        async with c.transaction():
            versions = state["cognitive_version"]
            if not await mental_state.lock(c, versions, mental_state.PRIVATE, at):
                await self.delay(c, job, at + timedelta(seconds=1))
                return False
            changed = await c.fetchval(
                """UPDATE experience SET interpretation=$2,reaction=$3,processed_at=$4
                WHERE id=$1 AND processed_at IS NULL RETURNING id""",
                exp["id"],
                judgment["interpretation"],
                judgment["reaction"],
                at,
            )
            if changed:
                if not retrospective:
                    await visual.consider(c, self.world, exp["id"], exp["origin"], at)
                details = {
                    "concern": (judgment["unresolved_question"] or "")[:180],
                    "motivation": judgment["interpretation"][:220]
                    if judgment["preferred_action"]
                    in ("CONTINUE_READING", "SAVE_FOR_LATER")
                    else "",
                    **{
                        key: judgment[key]
                        for key in ("valence", "activation")
                        if key in judgment
                    },
                }
                appraisal_event = await c.fetchval(
                    """UPDATE cognitive_event SET observation=observation || $2
                    WHERE identity=$1 AND processed_at IS NULL RETURNING id""",
                    f"appraisal:{exp['id']}",
                    details,
                )
                if retrospective:
                    await c.execute(
                        """UPDATE cognitive_event SET processed_at=$2 WHERE id=$1""", appraisal_event, at,
                    )
                else:
                    await mental_state.commit(
                        c,
                        appraisal_event,
                        "experience_appraised",
                        mental_state.PRIVATE,
                        versions,
                        {
                            **details,
                            "interpretation": judgment["interpretation"][:280],
                            "experience": exp["id"],
                        },
                        chosen["kind"] if chosen else judgment["preferred_action"],
                        at,
                        exp["occurred_at"],
                    )
                await c.execute(
                    """INSERT INTO decision_trace(at,origin,task,model,preferred,selected,reason,refs,
                    candidates,author,channel,outcome) VALUES($1,$2,'experience',$3,$4,$5,$6,$7,$8,$9,$10,$11)""",
                    at,
                    exp["origin"],
                    getattr(self.model, "used_models", {}).get(
                        "experience", getattr(self.model, "model", None)
                    ),
                    judgment["preferred_action"],
                    chosen["kind"] if chosen else "DO_NOTHING",
                    choice["motivation"] if choice else "subjective_preference",
                    [exp["origin"]],
                    list(candidates) + ["DO_NOTHING"],
                    target["author"] if target else None,
                    target["channel"] if target else None,
                    "queued" if chosen else "private",
                )
            if changed and self.cfg["retention"]:
                await remember(
                    c,
                    key=f"opinion:{exp['id']}",
                    kind="opinion",
                    origin=exp["origin"],
                    at=at,
                    topic=exp["kind"],
                    fact=("Retrospective assessment: " if retrospective else "") + judgment["interpretation"],
                    confidence=0.7,
                    importance=judgment["significance"],
                )
            if changed and not retrospective and exp["kind"] == "exercise" and exp["outcome"]["change"] < 0:
                await goals.create(
                    c,
                    self.world,
                    at,
                    exp["origin"],
                    "IMPROVE",
                    "Recover earlier exercise performance",
                    judgment["interpretation"],
                    judgment["significance"],
                    {
                        "performance": exp["outcome"]["performance"]
                        - exp["outcome"]["change"]
                    },
                )
            if changed and not retrospective and exp["kind"] == "session":
                await world_experience.request_followup(
                    c, self.world, exp, judgment, at
                )
                if judgment["unresolved_question"] and judgment["preferred_action"] == "CONTINUE_READING":
                    await goals.open_question(
                        c, self.world, exp["origin"], exp["facts"].get("domain", "reasoning"),
                        judgment["unresolved_question"], judgment["interpretation"],
                        at, judgment["engagement"],
                    )
            if not changed or not chosen:
                return
            hours = self.cfg["social_intention_hours"]
            if at >= exp["occurred_at"] + timedelta(hours=hours):
                return
            needs = await c.fetchval("SELECT needs FROM world")
            priority = 0.75 * judgment["desire_to_discuss"] + 0.25 * needs["social"]
            payload = {"experience": exp["id"]}
            if chosen["kind"] == "RESUME_TOPIC":
                payload.update(topic=chosen["topic"], message=target["id"])
            elif chosen["kind"] == "INITIATE_CONVERSATION":
                payload["question"] = chosen["question"]
            iid = await form_social(
                c,
                exp["origin"],
                chosen["kind"],
                target,
                at,
                hours,
                priority,
                chosen["motivation"],
                payload,
            )
            await c.execute(
                "UPDATE decision_trace SET intention_id=$2 WHERE origin=$1 AND task='experience'",
                exp["origin"],
                iid,
            )
            if await c.fetchval(
                "SELECT EXISTS(SELECT FROM outbox WHERE intention_id=$1)", iid
            ):
                return
            key = f"experience:{iid}"
            await enqueue(
                c,
                key,
                target,
                "experience" if chosen["kind"] == "SHARE_EXPERIENCE" else "social",
                str(exp["id"]),
                at,
                exp["occurred_at"] + timedelta(hours=hours),
            )
            await c.execute(
                "UPDATE outbox SET intention_id=$2,origin=$3,topic=$4 WHERE id=$1",
                key,
                iid,
                exp["origin"],
                exp["kind"],
            )

    async def review(self, c, job, at):
        goal = await c.fetchrow(
            """SELECT g.*,q.topic,q.question FROM goal g JOIN research_question q ON q.id=g.question_id
            WHERE g.id=$1 AND g.status='ACTIVE' AND q.status='open'""",
            job["detail"]["goal"],
        )
        if not goal:
            return
        needs = await c.fetchval("SELECT needs FROM world")
        available = await c.fetchval("SELECT kind FROM activity WHERE status='active'")
        if (
            available not in ("read", "rest", "review")
            or min(needs["attention"], needs["energy"]) < 0.22
        ):
            return
        options = {}
        for provider in PROVIDER_SWITCH:
            if not enabled(self.cfg, provider):
                continue
            if provider == "rss" and not await c.fetchval(
                """SELECT EXISTS(SELECT FROM media_item WHERE provider='rss' AND examined IS NULL
                AND (topic=$1 OR to_tsvector('simple',title || ' ' || topic)
                    @@ plainto_tsquery('simple',split_part($1,' ',1))))""",
                goal["topic"],
            ):
                continue
            if not configured(provider):
                continue
            count = await c.fetchval(
                "SELECT count(*) FROM event WHERE kind=$1 AND at>=$2",
                provider + ".read",
                self.world.day(at.astimezone(self.world.zone).date())[0].start,
            )
            if count < self.cfg[provider + "_sessions"]:
                options[provider] = {
                    "action": "investigate",
                    "question": goal["question"],
                    "evidence_refs": goal["evidence_refs"],
                    "priority": 0.6 * goal["priority"] + 0.4 * needs["curiosity"],
                }
        if not options:
            return
        choice = await decision.select(
            self.model, options, {"needs": needs, "goal": goal["description"]}
        )
        async with c.transaction():
            provider = choice["selected_candidate"]
            if provider:
                kind = (
                    "INVESTIGATE_QUESTION"
                    if goal["kind"] in ("UNDERSTAND", "RESEARCH")
                    else "PURSUE_GOAL"
                )
                payload = {
                    "question": goal["question_id"],
                    "provider": provider,
                    "goal": goal["id"],
                }
                iid = await c.fetchval(
                    """INSERT INTO intention(identity,origin,goal_id,kind,motivation,evidence_refs,payload,
                    priority,created_at,updated_at,earliest_at,expires_at) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$9,$9,$10)
                    ON CONFLICT(identity) DO UPDATE SET identity=excluded.identity RETURNING id""",
                    f"investigate:{job['id']}",
                    job["id"],
                    goal["id"],
                    kind,
                    choice["motivation"],
                    choice["evidence_refs"],
                    payload,
                    goal["priority"],
                    at,
                    at + timedelta(days=self.cfg["working_days"]),
                )
                await schedule(
                    c,
                    at,
                    provider + ".read",
                    f"investigate:{job['id']}",
                    {"goal": goal["id"], "intention": iid},
                    job["id"],
                )
            await c.execute(
                """INSERT INTO decision_trace(at,origin,goal_id,task,model,candidates,preferred,selected,reason,refs,outcome)
                VALUES($1,$2,$3,'decision',$4,$5,$6,$6,$7,$8,$9)""",
                at,
                job["id"],
                goal["id"],
                getattr(self.model, "used_models", {}).get(
                    "decision", getattr(self.model, "model", None)
                ),
                list(options) + ["DO_NOTHING"],
                provider or "DO_NOTHING",
                choice["motivation"],
                choice["evidence_refs"],
                "queued" if provider else "private",
            )
            await c.execute(
                "UPDATE goal SET review_at=$2 WHERE id=$1",
                goal["id"],
                at + timedelta(minutes=self.cfg["review_interval_minutes"]),
            )

    async def work(self, c):
        at = self.clock()
        # A session-level worker lock is held by Workers.run. The deadline also recovers abandoned leases.
        job = await c.fetchrow(
            """UPDATE event SET status='leased',due=$1::timestamptz+interval '3 minutes'
            WHERE id=(SELECT id FROM event WHERE status IN ('pending','leased') AND due<=$1
            AND (kind='rss.poll' OR due<$1::timestamptz-interval '15 minutes' OR NOT EXISTS(SELECT FROM inbound WHERE state='pending' AND due<=$1))
            ORDER BY CASE kind WHEN 'reflection.run' THEN 0 WHEN 'rss.poll' THEN 1 ELSE 2 END,due,id
            FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""",
            at,
        )
        if not job:
            return False
        runtime.stage("lease", job=job["id"])
        runtime.stage(job["kind"] if job["kind"] in {
            "goal.review","visual.consider","visual.share","experience.interpret",
            "rss.poll","conversation.summarize","reflection.run","rss.read","youtube.read","web.read"
        } else "unknown job")
        try:
            if (
                job["kind"] in ("goal.review", "experience.interpret")
                and not self.cfg["optional_models"]
            ):
                await self.delay(c, job, at + timedelta(hours=1))
                return True
            if job["kind"] == "goal.review":
                await self.review(c, job, at)
            elif job["kind"] == "visual.consider":
                await visual.plan_autonomous(c, self.world, self.model, job, at)
            elif job["kind"] == "visual.share":
                await visual.evaluate_share(c, self.world, self.model, self.authorized, job, at)
            elif job["kind"] == "experience.interpret":
                if await self.interpret_experience(c, job, at) is False:
                    return True
            elif job["kind"] == "rss.poll":
                await self.poll(c, job, at)
            elif job["kind"] == "conversation.summarize":
                if not await self.summarize_thread(c, job):
                    return True
                await c.execute(
                    "UPDATE event SET checkpoint='{}' WHERE id=$1", job["id"]
                )
            elif job["kind"] == "reflection.run":
                if (
                    self.cfg["reflection"]
                    and self.cfg["retention"]
                    and self.cfg["optional_models"]
                ):
                    if (
                        await c.fetchval(
                            "SELECT kind FROM activity WHERE status='active'"
                        )
                        != "sleep"
                    ):
                        await self.delay(c, job, at + timedelta(minutes=30))
                        return True
                    await reflection.step(c, job, at, self.world, self.model)
                    return True
            elif job["kind"] in ("rss.read", "youtube.read", "web.read"):
                iid = job["detail"].get("intention")
                if iid:
                    active = await c.fetchval(
                        """UPDATE intention SET status=CASE WHEN expires_at<=$2 THEN 'EXPIRED'
                        ELSE 'EXECUTING' END,updated_at=$2 WHERE id=$1 AND status IN ('PENDING','DEFERRED','EXECUTING')
                        RETURNING status""",
                        iid,
                        at,
                    )
                    if active != "EXECUTING":
                        await c.execute(
                            "UPDATE event SET status='expired' WHERE id=$1", job["id"]
                        )
                        return True
                if not await self.read(c, job, at):
                    if iid:
                        await c.execute(
                            """UPDATE intention SET status='DEFERRED',last_reason='reading_in_progress',
                            earliest_at=(SELECT coalesce(due,$3) FROM event WHERE id=$2),updated_at=$3 WHERE id=$1""",
                            iid,
                            job["id"],
                            at,
                        )
                    return True
                if iid:
                    done = await c.fetchval(
                        "SELECT EXISTS(SELECT FROM experience x JOIN event e ON e.id=x.origin WHERE e.cause=$1)",
                        job["id"],
                    )
                    await c.execute(
                        "UPDATE intention SET status=$2,last_reason=$3,updated_at=$4 WHERE id=$1",
                        iid,
                        "FULFILLED" if done else "ABANDONED",
                        "examined" if done else "no_evidence",
                        at,
                    )
            else:
                raise InvalidModelOutput("unknown job")
            runtime.stage("finish")
            await c.execute("UPDATE event SET status='done' WHERE id=$1", job["id"])
        except InvalidModelOutput:
            runtime.stage("invalid", outcome="failed")
            async with c.transaction():
                if job["kind"] in ("rss.read", "youtube.read", "web.read"):
                    if not job["checkpoint"]:
                        await self.stage(c, job, at, "selection", "candidate_selection_failed")
                    elif "note" in job["checkpoint"]:
                        await self.stage(c, job, at, "appraisal", "appraisal_failed")
                if job["detail"].get("intention"):
                    await c.execute(
                        "UPDATE intention SET status='ABANDONED',last_reason='invalid_model_output',updated_at=$2 WHERE id=$1",
                        job["detail"]["intention"],
                        at,
                    )
                await self.trace(c, job, at, "NO_ACTION", "invalid_model_output")
                await c.execute(
                    "UPDATE event SET status='failed' WHERE id=$1", job["id"]
                )
        except Exception as e:
            n = job["attempts"] + 1
            runtime.stage("retry policy", outcome="exception")
            budget = isinstance(e, RuntimeError) and str(e) == "daily model budget"
            durable_retry = job["kind"] == "experience.interpret" and (
                job["detail"].get("retrospective") or at - job["at"] >= timedelta(minutes=15)
            ) and isinstance(e, (TimeoutError, aiohttp.ClientConnectionError))
            await c.execute(
                """UPDATE event SET attempts=$2,status=$3,due=$4 WHERE id=$1""",
                job["id"],
                job["attempts"] if budget else min(n, self.cfg["retry_limit"]) if durable_retry else n,
                "failed" if not (budget or durable_retry) and n >= self.cfg["retry_limit"] else "pending",
                at
                + timedelta(seconds=3600 if budget or (durable_retry and n >= self.cfg["retry_limit"])
                            else min(1800, 15 * 2 ** min(8, n))),
            )
            if job["detail"].get("intention"):
                await c.execute(
                    """UPDATE intention SET status=$2,last_reason=$3,updated_at=$4,attempts=attempts+1
                    WHERE id=$1""",
                    job["detail"]["intention"],
                    "DEFERRED",
                    type(e).__name__,
                    at,
                )
                if not budget and n >= self.cfg["retry_limit"]:
                    await c.execute(
                        """UPDATE intention SET status='ABANDONED',last_reason='retry_limit',updated_at=$2
                        WHERE id=$1 AND status='DEFERRED'""",
                        job["detail"]["intention"], at,
                    )
            log("experience.retry", ref=job["id"], error=type(e).__name__)
        return True
