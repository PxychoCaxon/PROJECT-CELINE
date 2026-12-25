"""Explicit, versioned read models. Never select a column merely because it exists."""

from pathlib import Path

FIELDS = {
    name: fields.split()
    for name, fields in (
        line.split("|")
        for line in Path(__file__).with_name("fields.txt").read_text().splitlines()
    )
}

# Collection, record time (- if absent), primary key (defaults to id).
GROUPS = {
    "Cognition": """
cognitive_state updated_at author,channel
cognitive_transition - event_id
cognitive_event occurred_at
decision_trace at
reflection_segment - run,author,channel,level,part""",
    "Memory": """
memory at
memory_link at earlier,later,relation
memory_evidence at memory_id,origin
memory_provenance - memory_id,origin,record_key
memory_abstraction at memory_id,origin,mechanism
epistemic_proposition created_at
epistemic_evidence at
epistemic_revision at
belief_exposure communicated_at message_id,proposition_id
preference - author""",
    "Curiosity": """
research_question updated
research_evidence - question_id,origin
investigation_attempt at origin
interest last_used topic
discovery_motivation created_at experience_id
experience occurred_at
media_item discovered key
media_stage at opportunity,stage
media_encounter at session,item""",
    "Intentions": """
intention updated_at
goal last_progress_at
intention_transition at""",
    "World": """
activity starts
world cursor_at
commitment starts
incident starts appointment
world_actor -
world_observation observed_at
research_protocol - domain
institutional_budget day day
institutional_review - assessment
institutional_offer available_at
assessment_episode decision_at activity_id
assessment_action - activity_id,sequence,actor
assessment_followup requested_at origin""",
    "Development": """
development_revision observed_at activity_id
strategy_attempt occurred_at activity_id
confidence_evidence - memory_id,relation,lineage
world_belief_revision revised_at observer,proposition,observation""",
    "Communications": """
inbound at
outbox due
conversation_thread last_user author,channel
checkin evaluated intent
voice_call updated_at""",
    "Artifacts": """
visual_artifact updated_at
visual_revision created_at
visual_evidence - revision_id,origin
visual_render_job next_at""",
    "Diagnostics": """
media_provider_health checked provider
feed_health checked source
daily_usage day day,task
runtime_counter day day,metric""",
    "Ledger": "event at",
}
CAT = {}
for page, specs in GROUPS.items():
    for spec in specs.strip().splitlines():
        name, when, *key = spec.split()
        CAT[name] = dict(
            page=page,
            when=None if when == "-" else when,
            key=(key or ["id"])[0].split(","),
            fields=FIELDS[name],
        )
assert CAT.keys() == FIELDS.keys()

FILTERS = {
    "open": ("research_question", "status='open'"),
    "ask": ("intention", "kind='ASK_QUESTION'"),
    "expectations": (
        "conversation_thread",
        "expectation IS NOT NULL OR unresolved IS NOT NULL",
    ),
    "reflection": ("event", "kind='reflection.run'"),
    "jobs": ("event", "status IN ('pending','leased','failed')"),
    "pending": ("inbound", "state='pending'"),
    "delivery": ("outbox", "state IN ('pending','sending','uncertain')"),
    "backlog": ("cognitive_event", "processed_at IS NULL"),
    "deferred": ("intention", "status='DEFERRED'"),
}
LEDGER = {
    "event": "kind",
    "activity": "kind",
    "memory": "topic",
    "research_question": "question",
    "interest": "topic",
    "experience": "kind",
    "goal": "description",
    "intention_transition": "status",
    "development_revision": "domain",
    "strategy_attempt": "domain",
    "visual_revision": "summary",
    "outbox": "reason",
    "world_belief_revision": "proposition",
    "inbound": "state",
}
SEARCH = {
    **LEDGER,
    "intention": "motivation",
    "media_item": "title",
    "visual_artifact": "title",
    "decision_trace": "reason",
    "assessment_followup": "question",
    "epistemic_proposition": "claim",
    "epistemic_evidence": "assessment",
}
