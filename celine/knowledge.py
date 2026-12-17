"""Shared retrieval and evidence-preserving revisions for private and independent experiences."""

import math
import re
from datetime import timedelta

from .db import event

ALIASES = {
    "cooperation": (
        "reciprocal altruism",
        "repeated games",
        "iterated game",
        "cooperation",
        "reciprocity",
        "prisoner's dilemma",
    ),
    "evolution": ("natural selection", "evolution", "fitness", "adaptation"),
    "visual art": ("drawing", "sketch", "artwork", "illustration", "painting"),
    "cognition": ("cognitive bias", "decision making", "heuristic"),
}
STOP = {
    "about",
    "what",
    "that",
    "with",
    "from",
    "have",
    "this",
    "could",
    "would",
    "your",
    "remember",
    "were",
    "when",
    "does",
    "there",
    "which",
    "please",
    "the",
    "you",
    "and",
    "for",
    "was",
}


def terms(text):
    return {w for w in re.findall(r"[^\W_]{3,}", text.casefold()) if w not in STOP}


def concepts(text):
    folded = text.casefold()
    return sorted(
        k for k, aliases in ALIASES.items() if any(s in folded for s in aliases)
    )


def cosine(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    denom = math.sqrt(sum(x * x for x in a) * sum(x * x for x in b))
    return max(0, min(1, sum(x * y for x, y in zip(a, b)) / denom)) if denom else 0.0


def importance(text, related, weights, evidence=()):
    words = terms(text)
    similarities = [
        len(words & terms(m["fact"])) / max(1, len(words | terms(m["fact"])))
        for m in related
    ]
    features = {
        "usefulness": min(1, len(words) / 18),
        "personal": float(
            bool(
                words
                & {
                    "prefer",
                    "preference",
                    "project",
                    "learned",
                    "curious",
                    "interest",
                    "drawing",
                }
            )
        ),
        "novelty": 1 - max(similarities, default=0),
        "significance": float(
            bool(
                words
                & {
                    "important",
                    "disagreement",
                    "contradiction",
                    "missed",
                    "changed",
                    "disagree",
                }
            )
        ),
        "recurrence": min(1, sum(s > 0.15 for s in similarities) / 3),
        "continuity": float(
            "?" in text
            or bool(
                words
                & {
                    "meeting",
                    "commitment",
                    "appointment",
                    "question",
                    "tomorrow",
                    "unresolved",
                }
            )
        ),
    }
    lexical = sum(weights[k] * v for k, v in features.items()) / sum(weights.values())
    consequence = max(
        (0.70 * item["significance"] + 0.30 * item["goal_relevance"]
         for item in evidence if words & terms(item["description"])), default=0.0,
    )
    return max(lexical, consequence)


def embedding_parts(vector):
    if isinstance(vector, dict):
        return vector.get("values"), vector.get("space")
    return vector, None


async def retrieve(
    c, author, channel, query, at, limit=10, vector=None, categories=None
):
    vector, space = embedding_parts(vector)
    keys = sorted(terms(query))[:40]
    tags = concepts(query)
    native = vector and await c.fetchval("SELECT to_regtype('vector') IS NOT NULL")
    ordering = (
        """CASE WHEN embedding_space IS NOT DISTINCT FROM $8::text
        AND cardinality(embedding)=cardinality($7::real[])
        THEN embedding::vector <=> $7::real[]::vector END ASC NULLS LAST,"""
        if native
        else ""
    )
    args = [author, channel, at, tags, " OR ".join(keys), categories]
    if native:
        args.extend((vector, space))
    rows = await c.fetch(
        """SELECT id,topic,fact,confidence,importance,at,source,category,origin,inferred,
        concepts,embedding,embedding_space,author,confirmed FROM memory WHERE NOT superseded AND (review_at IS NULL OR review_at>$3)
        AND (author IS NULL OR (author=$1 AND channel=$2)) AND at<=$3
        AND ($6::text[] IS NULL OR category=ANY($6))
        ORDER BY """
        + ordering
        + """(concepts && $4::text[]) DESC,
        ts_rank(to_tsvector('simple',fact||' '||topic),websearch_to_tsquery('simple',$5)) DESC,
        at DESC,id DESC LIMIT 128""",
        *args,
    )

    def rank(m):
        words = terms(m["topic"] + " " + m["fact"])
        overlap = len(words.intersection(keys)) / max(1, min(len(words), len(keys)))
        semantic = max(
            cosine(m["embedding"], vector) if m["embedding_space"] == space else 0.0,
            float(bool(set(tags).intersection(m["concepts"]))),
        )
        age = max(0, (at - (m["confirmed"] or m["at"])).total_seconds() / 86400)
        return (
            0.30 * semantic
            + 0.20 * overlap
            + 0.15 * m["importance"]
            + 0.10 * math.exp(-age / 45)
            + 0.10 * m["confidence"]
            + 0.10 * (author is not None and m["author"] == author)
            + 0.05 * overlap
        )

    result = []
    for m in sorted(rows, key=rank, reverse=True)[:limit]:
        out = {k: v for k, v in m.items() if k not in ("embedding", "embedding_space", "author")}
        words = terms(m["topic"] + " " + m["fact"])
        out["match"] = max(
            float(bool(set(tags).intersection(m["concepts"]))),
            cosine(m["embedding"], vector) if m["embedding_space"] == space else 0.0,
            len(words.intersection(keys)) / max(1, min(len(words), len(keys))),
        )
        out["relevance"] = round(rank(m), 3)
        result.append(out)
    if result:
        by_id = {m["id"]: m for m in result}
        edges = await c.fetch(
            """SELECT earlier,later,relation,l.confidence,l.evidence,
            a.fact AS prior,b.fact AS subsequent FROM memory_link l JOIN memory a ON a.id=l.earlier
            JOIN memory b ON b.id=l.later WHERE (earlier=ANY($1::bigint[]) OR later=ANY($1::bigint[]))
            AND (a.author IS NULL OR (a.author=$2 AND a.channel=$3))
            AND (b.author IS NULL OR (b.author=$2 AND b.channel=$3))
            AND l.at<=$4 AND a.at<=$4 AND b.at<=$4 ORDER BY l.at DESC LIMIT 8""",
            list(by_id),
            author,
            channel,
            at,
        )
        for e in edges:
            for key in ("earlier", "later"):
                if e[key] in by_id:
                    by_id[e[key]].setdefault("related_evidence", []).append(
                        {
                            "relation": e["relation"],
                            "ref": e["evidence"],
                            "related_id": e["later"]
                            if key == "earlier"
                            else e["earlier"],
                            "prior": e["prior"][:140],
                            "subsequent": e["subsequent"][:140],
                        }
                    )
    return result


async def cognitive_recall(c, author, channel, query, at, limit, state, vector=None):
    """Reserve recall space for open concerns, episodes, beliefs and impressions."""
    concern = next(iter(state.get("subjective_state", {}).get("concerns", [])), {})
    clue = concern.get("text", "")
    episodic, beliefs, relational = (
        ("episode", "conversation"),
        ("opinion", "hypothesis"),
        ("impression",),
    )
    ranked = await retrieve(c, author, channel, query, at, limit + 6, vector)
    cues = f"{query} {clue}" if clue else query
    channels = {}
    for key, kinds, count in (
        ("episodic_memory", episodic, 2),
        ("beliefs_and_opinions", beliefs, 3),
        ("participant_impressions", relational, 2),
    ):
        direct = [m for m in ranked if m["category"] in kinds and m["match"] > 0]
        additional = await retrieve(
            c, author, channel, cues, at, count, categories=kinds
        )
        channels[key] = list({m["id"]: m for m in [*direct, *additional]}.values())[
            :count
        ]
    channels["reported_facts"] = [
        m for m in ranked if m["category"] not in (*episodic, *beliefs, *relational)
    ][:limit]
    return channels


async def remember(
    c,
    *,
    key,
    kind,
    origin,
    at,
    topic,
    fact,
    confidence,
    importance,
    author=None,
    channel=None,
    source=None,
    inferred=True,
    embedding=None,
):
    if not 0 <= confidence <= 1 or not 0 <= importance <= 1 or not fact.strip():
        raise ValueError("invalid memory")
    tags = concepts(topic + " " + fact)
    embedding, space = embedding_parts(embedding)
    return await c.fetchval(
        """INSERT INTO memory(identity,category,origin,at,topic,fact,confidence,importance,
        author,channel,source,inferred,confirmed,concepts,embedding,review_at,embedding_space) VALUES($1,$2,$3,$4,$5,$6,
        $7,$8,$9,$10,$11,$12,$4,$13,$14,$15,$16) ON CONFLICT DO NOTHING RETURNING id""",
        key,
        kind,
        origin,
        at,
        topic[:180],
        fact[:900],
        confidence,
        importance,
        author,
        channel,
        source,
        inferred,
        tags,
        embedding,
        at + timedelta(days=30) if importance < 0.45 else None,
        space,
    )


async def link(c, earlier, later, relation, origin, confidence, at):
    if (
        relation
        not in (
            "SUPPORTS",
            "CONTRADICTS",
            "RELATED_TO",
            "SPECIALIZATION_OF",
            "EXAMPLE_OF",
            "DISCOVERED_THROUGH",
        )
        or earlier == later
    ):
        raise ValueError("invalid memory relation")
    new = await c.fetchval(
        """INSERT INTO memory_link VALUES($1,$2,$3,$4,$5,$6)
        ON CONFLICT DO NOTHING RETURNING earlier""",
        earlier,
        later,
        relation,
        origin,
        confidence,
        at,
    )
    if new and relation in ("CONTRADICTS", "SUPPORTS"):
        source = await c.fetchrow(
            """SELECT m.source,m.origin,e.kind
            FROM memory m LEFT JOIN event e ON e.id=m.origin WHERE m.id=$1""", later,
        )
        if source["source"]:
            lineage, factor = "inbound:" + source["source"], 1.0
        elif source["kind"] and source["kind"].startswith(("assessment.", "institution.", "activity.")):
            lineage, factor = "event:" + str(source["origin"]), 1.0
        else:
            # Reproducing sources with unknown independence cannot provide
            # repeated confidence increases for this proposition.
            lineage, factor = "unverified", 0.5
        delta = (0.05 if relation == "SUPPORTS" else -0.2) * confidence * factor
        counted = await c.fetchval(
            """INSERT INTO confidence_evidence VALUES($1,$2,$3,$4,$5)
            ON CONFLICT DO NOTHING RETURNING memory_id""", earlier, relation, lineage, origin, delta,
        )
        if counted is None:
            return
        await c.execute(
            """UPDATE memory SET confidence=CASE WHEN $2::real>0 THEN greatest(confidence,least(.98,confidence+$2))
            ELSE least(confidence,greatest(.1,confidence+$2)) END,
            confirmed=greatest(confirmed,$3),
            review_at=CASE WHEN review_at <= $3 AND $2 > 0 AND $4 AND importance>=.3 AND NOT superseded
            THEN $3::timestamptz+interval '30 days' ELSE review_at END WHERE id=$1""",
            earlier, delta, at, factor == 1.0,
        )
        await event(
            c,
            at,
            "memory.belief.revised",
            str(earlier),
            parent_id=origin,
            relation=relation,
            evidence=later,
            dependence="established_lineage" if factor == 1.0 else "unverified_lineage",
        )
