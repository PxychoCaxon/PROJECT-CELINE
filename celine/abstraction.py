"""Retrieve tentative mechanisms and their applicability conditions separately from facts."""

from .cognition import string
from .model_output import InvalidModelOutput


MECHANISMS = {
    "independent_redundancy": ("single point of failure", "shared failure", "common mode", "redundancy"),
    "delayed_feedback": ("delayed feedback", "response lag", "feedback delay", "overshoot"),
    "repeated_exchange": ("repeated games", "reciprocity", "future encounters", "shadow of the future"),
    "costly_signaling": ("costly signal", "credible commitment", "hard to fake", "costly signalling"),
    "selection_pressure": ("selection pressure", "differential survival", "selective advantage"),
}

EXTRACT = """
If a checked passage suggests one of the supplied mechanisms, optionally add abstraction with
mechanism (a supplied key), mapping (which source elements play which roles), condition
(what must hold), boundary (where extrapolation fails), and implication (a testable consequence).
Each text field has a maximum length of 300 characters. Omit this field for superficial resemblances.
"""


def candidate(raw):
    if not isinstance(raw, dict) or set(raw) != {"mechanism", "mapping", "condition", "boundary", "implication"}:
        raise InvalidModelOutput("abstraction fields")
    mechanism = string(raw, "mechanism", 80)
    if mechanism not in MECHANISMS:
        raise InvalidModelOutput("unknown mechanism")
    return {
        "mechanism": mechanism,
        **{key: string(raw, key, 300) for key in ("mapping", "condition", "boundary", "implication")},
    }


async def save(c, memory, origin, hypothesis, at):
    await c.execute(
        """INSERT INTO memory_abstraction(memory_id,origin,mechanism,mapping,condition,boundary,implication,at)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT DO NOTHING""",
        memory, origin, hypothesis["mechanism"], hypothesis["mapping"], hypothesis["condition"],
        hypothesis["boundary"], hypothesis["implication"], at,
    )


async def recall(c, author, channel, query, at):
    folded = query.casefold()
    kinds = [name for name, cues in MECHANISMS.items() if any(cue in folded for cue in cues)]
    if not kinds:
        return []
    rows = await c.fetch(
        """SELECT DISTINCT ON (a.mechanism) a.mechanism,a.memory_id,a.mapping,a.condition,a.boundary,
            a.implication,m.fact AS source_claim,p.passage
        FROM memory_abstraction a JOIN memory m ON m.id=a.memory_id
        JOIN memory_provenance p ON p.memory_id=m.id AND p.origin=a.origin
        WHERE a.mechanism=ANY($1::text[]) AND a.at<=$2 AND NOT m.superseded
        AND (m.author IS NULL OR (m.author,m.channel)=($3,$4)) AND p.passage IS NOT NULL
        ORDER BY a.mechanism,a.at DESC,a.memory_id DESC,p.record_key LIMIT 3""",
        kinds, at, author, channel,
    )
    return [
        {**dict(row), "status": "tentative analogy; check applicability before transfer"}
        for row in rows
    ]
