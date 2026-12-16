"""Bound choices to the actual opportunities and evidence supplied by the runtime."""

from .cognition import decide, number, string
from .language import InvalidModelOutput


async def select(model, candidates, state):
    def validate(raw):
        if set(raw) != {"selected_candidate", "motivation", "confidence", "evidence_refs"}:
            raise InvalidModelOutput("decision fields")
        selected = raw["selected_candidate"]
        if selected is not None and (not isinstance(selected, str) or selected not in candidates):
            raise InvalidModelOutput("unknown candidate")
        refs = raw["evidence_refs"]
        allowed = candidates[selected]["evidence_refs"] if selected else []
        if (
            not isinstance(refs, list)
            or any(type(ref) is not int or ref not in allowed for ref in refs)
            or selected
            and not refs
        ):
            raise InvalidModelOutput("decision evidence")
        return dict(
            selected_candidate=selected,
            motivation=string(raw, "motivation", 400),
            confidence=number(raw, "confidence"),
            evidence_refs=refs,
        )

    return await decide(
        model,
        "decision",
        "Choose one supplied candidate ID or null to do nothing. Return selected_candidate, motivation, confidence (0..1), evidence_refs drawn only from that candidate. Incorporate a topic in conversation only if it fits the participant's actual message.",
        {"opportunities": candidates, "state": state},
        validate,
    )
